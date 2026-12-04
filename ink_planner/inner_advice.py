"""Bounded, optional ordering advice for semantic premise proof attempts.

The model is a small linear scorer, not executable producer code. It only ranks
structurally matching law applications. Every proposed proof still needs replay.
The caller reserves half its construction work and alternates ordinary/advised
unique proof slots. This scorer controls only the advisory lane.
"""
from collections import OrderedDict
import hashlib
import json
import math
import time

FEATURES = ('conditions', 'known_conditions', 'steps', 'estimated_work',
            'accepted', 'rejected', 'remaining_checks')
DEFAULT_WEIGHTS = dict(conditions=4.0, known_conditions=-4.0,
                       estimated_work=0.01, accepted=-1.0, rejected=1.0)


class InnerAdvice:
    MAX_MODEL_BYTES = 8192
    MAX_LAWS = 16384
    MAX_MATCHES = 256
    MAX_HISTORY = 256
    MAX_INDEX_BYTES = 2_000_000
    MAX_QUERY_SECONDS = 0.02

    def __init__(self, weights=None):
        weights = DEFAULT_WEIGHTS if weights is None else weights
        if not isinstance(weights, dict) or not set(weights) <= set(FEATURES):
            raise ValueError('unknown inner-advice features')
        if any(type(v) not in (int, float) or abs(v) > 1e6 or not math.isfinite(v)
               for v in weights.values()):
            raise ValueError('bounded finite inner-advice weights required')
        self.weights = dict(weights)
        self.history = OrderedDict()
        self.index = {}
        self.catalogue = None
        self.indexed = 0
        self.ordinals = {}
        self.index_bytes = 0
        self.queries = self.scored = self.fallbacks = 0
        self.elapsed_ns = 0

    @classmethod
    def load(cls, path):
        with open(path, 'rb') as source:
            data = source.read(cls.MAX_MODEL_BYTES + 1)
        if len(data) > cls.MAX_MODEL_BYTES:
            raise ValueError('inner-advice model byte budget')
        model = json.loads(data)
        if not isinstance(model, dict) or set(model) != {'schema', 'weights'} or type(model['schema']) is not int or model['schema'] != 1:
            raise ValueError('inner-advice model schema')
        return cls(model['weights'])

    @staticmethod
    def head(term, params=()):
        node = term['node']
        shape = '*' if isinstance(node, dict) and node.get('Free') in params else (
            'Op:' + node['Op'][0] if isinstance(node, dict) and 'Op' in node else
            next(iter(node)) if isinstance(node, dict) else node)
        return json.dumps(term['sort'], sort_keys=True, separators=(',', ':')), shape

    def candidates(self, goal, objects, match, substitute, work):
        """Exact typed-head retrieval, followed by the ordinary matcher.

        None means use the existing full scan; an empty list is an exact miss.
        The discovery index never checks a theorem or supplies a premise.
        """
        if len(objects) > self.MAX_LAWS:
            self.fallbacks += 1
            return None
        if self.catalogue is not objects or self.indexed != len(objects):
            self.index = {}
            self.ordinals = {}
            self.index_bytes = 0
            for position, (ident, law) in enumerate(objects.items()):
                head = self.head(law['from'], law['params'])
                self.index_bytes += len(head[0].encode()) + len(str(head[1]).encode()) + len(ident) + 8
                if self.index_bytes > self.MAX_INDEX_BYTES:
                    self.index.clear()
                    self.ordinals.clear()
                    self.catalogue = None
                    self.indexed = self.index_bytes = 0
                    self.fallbacks += 1
                    return None
                self.index.setdefault(head, []).append(ident)
                self.ordinals[ident] = position
            self.catalogue, self.indexed = objects, len(objects)
        head = self.head(goal['from'])
        # Preserve insertion order across universal and concrete patterns.
        ids = set(self.index.get(head, ())) | set(self.index.get((head[0], '*'), ()))
        rows = []
        before = work[0]
        deadline = time.monotonic() + self.MAX_QUERY_SECONDS
        for ident in sorted(ids, key=self.ordinals.__getitem__):
            law = objects[ident]
            if work[0] <= 0 or len(rows) >= self.MAX_MATCHES or time.monotonic() >= deadline:
                self.fallbacks += 1
                work[0] = before
                return None
            work[0] -= 1
            args = {}
            if match(law['from'], goal['from'], law['params'], args) and set(args) == set(law['params']) and substitute(law['to'], args) == goal['to']:
                rows.append((ident, law, args))
        return rows

    def order(self, goal, rows, premises, remaining_checks, slots):
        """Rank the bounded advisory lane; the caller reserves ordinary work.

        The obligation, source premises, matching laws, remaining budget and
        outcome history form the advisory request. Premise similarity is only
        a scoring feature; callers still construct and check ordinary proofs.
        """
        started = time.perf_counter_ns()
        self.queries += 1
        if slots <= 1 or len(rows) <= 1:
            return rows
        try:
            deadline = time.monotonic() + self.MAX_QUERY_SECONDS
            known = {json.dumps(p, sort_keys=True, separators=(',', ':')) for p in premises}
            ranked = []
            for i, (ident, law, args) in enumerate(rows):
                from .semantic_search import substitute, children
                conditions = [dict(**{'from': substitute(c['from'], args), 'to': substitute(c['to'], args)}) for c in law['conditions']]
                stack = [goal['from'], goal['to']]
                nodes = 0
                while stack:
                    nodes += 1
                    if nodes > 2048 or time.monotonic() >= deadline:
                        self.fallbacks += 1
                        return rows
                    stack.extend(children(stack.pop()))
                accepted, rejected = self.history.get(ident, (0, 0))
                features = dict(conditions=len(conditions),
                    known_conditions=sum(c['from'] == c['to'] or json.dumps(c, sort_keys=True, separators=(',', ':')) in known for c in conditions),
                    steps=1, estimated_work=nodes * (1 + len(conditions)),
                    accepted=accepted, rejected=rejected, remaining_checks=remaining_checks)
                score = sum(self.weights.get(n, 0.0) * value for n, value in features.items())
                if not math.isfinite(score):
                    self.fallbacks += 1
                    return rows
                ranked.append((score, i))
            ranked.sort()
            self.scored += len(rows)
            return [rows[i] for _, i in ranked]
        finally:
            self.elapsed_ns += time.perf_counter_ns() - started

    def observe(self, proof, accepted):
        # A failed full proof is a search outcome, never a false-lemma label.
        pending = [proof]
        visited = set()
        while pending:
            value = pending.pop()
            if isinstance(value, dict):
                if isinstance(value.get('Use'), dict) and 'law' in value['Use']:
                    visited.add(value['Use']['law'])
                pending.extend(value.values())
            elif isinstance(value, list):
                pending.extend(value)
            if len(pending) + len(visited) > 4096:
                return
        for ident in sorted(visited):
            yes, no = self.history.pop(ident, (0, 0))
            self.history[ident] = (min(1024, yes + bool(accepted)), min(1024, no + (not accepted)))
            while len(self.history) > self.MAX_HISTORY:
                self.history.popitem(last=False)

    def receipt(self):
        model = dict(schema=1, weights=self.weights)
        return dict(model=model, sha256=hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest(),
                    queries=self.queries, scored=self.scored, fallbacks=self.fallbacks,
                    ordering_ns=self.elapsed_ns, history_entries=len(self.history),
                    index_key_bytes=self.index_bytes, index_key_byte_limit=self.MAX_INDEX_BYTES,
                    ordinary_slots='half premise-construction work; alternating unique proof slots',
                    scope='Optional premise-proof ordering only; every full proposal requires source-bound replay')
