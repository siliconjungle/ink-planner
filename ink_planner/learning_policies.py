"""Benchmark-local planner adapters. All edges retain the ordinary plan checker."""
import hashlib
import json
import math
from pathlib import Path
import time

from .learning_protocol import fingerprint, write


def features(state, default):
    operations = []
    pending = [state['core']['program']]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            operations.extend(str(k) for k in value if k in ('Call', 'Method', 'If', 'Lambda', 'Binary'))
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    return [1.0, math.log1p(max(0, default))/10,
        *[math.log1p(operations.count(k))/10 for k in ('Call', 'Method', 'If', 'Lambda', 'Binary')],
        float(bool(state.get('representation'))), float(bool(state.get('physical')))]


def law_ids(value):
    found = set()
    if isinstance(value, dict):
        if isinstance(value.get('law'), str): found.add(value['law'])
        for child in value.values(): found.update(law_ids(child))
    elif isinstance(value, list):
        for child in value: found.update(law_ids(child))
    return found


def install(request, directory):
    """Use existing public checker/priority/recipe boundaries, only in this child."""
    from . import compiled_planning as planning
    mode = request['mode']
    observations = []
    packages = {}
    providers = []
    original_check = planning.Planner.check
    original_priority = planning.Planner.structural_priority
    original_expand = planning.Planner.expand
    model = request.get('model') or dict(weights=[0.0]*9)
    useful = set((request.get('retrieval') or {}).get('useful_laws', []))
    stats=request.setdefault('policy_stats',dict(ranker_queries=0,retrieval_queries=0,retrieval_hits=0,llm_checked=[]))
    best=[None]

    def check(self, package):
        started = time.perf_counter_ns()
        row = dict(package_sha256=fingerprint(package), step_ids=[fingerprint(s) for s in package.get('steps', [])])
        try:
            state = original_check(self, package)
            default = original_priority(self, state)
            row.update(accepted=True, features=features(state, default),
                       source=state['source'], default_priority=default)
            packages[fingerprint(state)] = package
            if best[0] is None or default<best[0]:
                best[0]=default
                write(Path(directory)/'best-checked-plan.json',package)
            return state
        except Exception as error:
            row.update(accepted=False, error=str(error)[-1000:])
            raise
        finally:
            row['check_ns'] = time.perf_counter_ns()-started
            observations.append(row)
            with (Path(directory)/'attempts.jsonl').open('a') as stream:
                stream.write(json.dumps(row,separators=(',',':'))+'\n')

    def priority(self, state):
        default = original_priority(self, state)
        package = packages.get(fingerprint(state), {})
        if mode == 'retrieval':
            hits=len(law_ids(package)&useful);stats['retrieval_queries']+=1;stats['retrieval_hits']+=hits
            return default/(1+.1*hits)
        if mode in ('ranker', 'llm'):
            stats['ranker_queries']+=1
            x = features(state, default)
            score = sum(a*b for a, b in zip(model['weights'], x))
            # Bounded advisory preference. Actual selection still requires
            # checked applicability and the existing lifecycle measurements.
            return default/(1+.25/(1+math.exp(-max(-30, min(30, score)))))
        return default

    def expand(self, state, states):
        if mode != 'llm' or providers:
            yield from original_expand(self, state, states)
            return
        from .learning_provider import CodexProvider
        from ink_knowledge import Store, semantic_entry, identity
        from ink_knowledge.proposal_views import ProposalViews
        from .semantic_search import match, cost
        from producers.beta_specialization15 import free_parameters
        from producers.contract_proofs import context_for, proof_semantics
        location = Path(directory)/'llm'
        location.mkdir(parents=True, exist_ok=True)
        deadline = min(self.deadline, time.monotonic()+request['budgets']['llm_seconds'])
        provider = CodexProvider(location, deadline, token_budget=request['budgets']['llm_tokens'],model=request['llm_model'])
        providers.append(provider)
        core = location/'source.core.json'
        core.write_text(json.dumps(state['core']))
        semantic = location/'subject.json'
        notes = []
        candidate_row = None
        try:
            self.invoke('emit-semantic', core, '--core', '-o', semantic)
            subject = json.loads(semantic.read_text())
            exported = location/'obligations.json'
            self.invoke('emit-contract-obligations', core, '--core', '-o', exported)
            context = json.loads(exported.read_text())['definition_context']
            if not subject['functions']:raise ValueError('no complete semantic function available to propose against')
            focus=max(subject['functions'],key=lambda name:cost(subject['functions'][name]))
            body=subject['functions'][focus]
            obligation=dict(params=free_parameters(body),conditions=[],goal={'from':body,'to':body})
            task = dict(function=focus,obligation=obligation,definition_context=context_for(context,obligation),
                instruction='Propose a strictly cheaper exact equation applicable to one complete function body. No floating-point reassociation. List induction and word normalization are existing proof rules.',
                format=dict(params={'x': {'Value': 'U32'}}, conditions=[],
                    **{'from': {'sort': {'Value': 'U32'}, 'node': {'Op': ['binary:+', [
                        {'sort': {'Value': 'U32'}, 'node': {'Free': 'x'}},
                        {'sort': {'Value': 'U32'}, 'node': {'Word': 0}}]]}},
                       'to': {'sort': {'Value': 'U32'}, 'node': {'Free': 'x'}}}, proof='Normalize', dependencies=[]))
            proposal = provider.propose(task)
            for attempt in range(2):
                try:
                    declaration = dict(proposal, schema=1, semantics=proof_semantics(proposal['proof']))
                    declaration['definition_context'] = context_for(context,
                        dict(params=declaration['params'], conditions=declaration['conditions'],
                             goal={n: declaration[n] for n in ('from', 'to')}))
                    obj = semantic_entry(declaration)
                    ident = identity(obj)
                    view = ProposalViews(Store(self.root), {ident: obj}, location/f'view-{attempt}')
                    packet = view.bundle([ident])
                    path = location/'candidate.json'
                    path.write_text(json.dumps(packet))
                    self.invoke('knowledge-check', core, path)
                    for name, body in subject['functions'].items():
                        args = {}
                        if match(declaration['from'], body, declaration['params'], args) and set(args) == set(declaration['params']):
                            selection = dict(schema=1, semantics='ink-evidence-v1', input_core_sha256=state['source'], knowledge=packet,
                                applications=[dict(function=name, path=[], law=ident, arguments=args,
                                    premises=['Normalize']*len(declaration['conditions']))])
                            candidate_row = dict(status='proposal', label='LLM checked equation', recipe='llm',
                                steps=[dict(kind='rewrite', package=selection)])
                            break
                    if candidate_row is None:raise ValueError('checked theorem does not instantiate on a complete source function; preserve the supplied from term')
                    stats['llm_checked'].append(ident)
                    notes.append(dict(status='checked', candidate=ident, applicable=True))
                    break
                except Exception as error:
                    notes.append(dict(status='rejected', error=str(error)[-2000:]))
                    if attempt == 0:
                        proposal = provider.propose(dict(task, previous_candidate=proposal, checker_error=str(error)[-2000:], instruction='Repair the rejected proof using only the exact supplied context.'))
        except Exception as error:
            notes.append(dict(status='provider-failed', error=str(error)[-2000:]))
        write(location/'attempts.json', notes)
        # Keep an ordinary lane even when an attractive LLM proposal is wrong.
        if candidate_row is not None: yield candidate_row
        yield from original_expand(self, state, states)

    planning.Planner.check = check
    planning.Planner.structural_priority = priority
    planning.Planner.expand = expand
    return observations, providers
