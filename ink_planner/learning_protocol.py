"""Experiment isolation and accounting. None of these records grant proof authority."""
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import sqlite3
import statistics
import time

MODES = ('deterministic', 'retrieval', 'ranker', 'llm')
SPLITS = ('train', 'development', 'validation', 'final')


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def fingerprint(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def source_hash(path, expected):
    if expected.startswith('git-blob:'):
        digest = hashlib.sha1()
        digest.update(('blob '+str(Path(path).stat().st_size)+'\0').encode())
        with Path(path).open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
        return 'git-blob:'+digest.hexdigest()
    return file_hash(path)


def read(path, maximum=16_000_000):
    with Path(path).open('rb') as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError('benchmark input byte budget')
    return json.loads(raw)


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_bytes(encoded(value) + b'\n')
    os.replace(temporary, path)


def manifest(path):
    """Reject overlapping projects, families, private source files and workloads.

    Shared, immutable dependencies must be explicitly declared. A different
    function name or source path does not turn the same source into a holdout.
    Reading the manifest does not open final project contents.
    """
    value = read(path)
    if value.get('schema') != 1 or value.get('semantics') != 'ink-learning-benchmark-v1':
        raise ValueError('learning benchmark manifest schema')
    projects = value['projects']
    if not 4 <= len(projects) <= 256:
        raise ValueError('benchmark requires bounded train/development/validation/final projects')
    ownership = {kind: {} for kind in ('project', 'family', 'source', 'workload')}
    seen = set()
    for project in projects:
        split = project['split']
        if split not in SPLITS or not re.fullmatch('[A-Za-z0-9_-]{1,80}',project['id']) or project['id'] in seen:
            raise ValueError('unique project identities and explicit split required')
        seen.add(project['id'])
        if not project.get('families') or not project.get('files') or not project.get('entry'):
            raise ValueError('whole module graph, entry and transformation families required')
        if project['entry'] not in project['files']:
            raise ValueError('project entry absent from declared module graph')
        if project.get('scope') not in ('whole-project', 'published-module', 'designed-control'):
            raise ValueError('explicit project scope required; kernels are not whole projects')
        for name, digest in project['files'].items():
            relative = Path(name)
            valid = isinstance(digest,str) and (re.fullmatch('[0-9a-f]{64}',digest) or re.fullmatch('git-blob:[0-9a-f]{40}',digest))
            if relative.is_absolute() or '..' in relative.parts or not valid:
                raise ValueError('relative project paths and exact SHA256/Git blob identity required')
        groups = dict(project=[project.get('origin_project', project['id'])],
                      family=project['families'], source=project['files'].values(),
                      workload=[project['workload_sha256']])
        for kind, identifiers in groups.items():
            for identifier in identifiers:
                previous = ownership[kind].setdefault(identifier, split)
                if previous != split:
                    raise ValueError(f'{kind} leakage across {previous}/{split}: {identifier}')
    if {p['split'] for p in projects} != set(SPLITS):
        raise ValueError('all four data splits are required')
    return value


def verify_project(project, root):
    root = Path(root).resolve()
    for name, digest in project['files'].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or source_hash(path,digest) != digest:
            raise ValueError('frozen project module changed: ' + name)
        import re
        for dependency in re.findall(r'\bimport\s+"([^"\n]+)"',path.read_text()):
            if dependency.startswith('std:'):continue
            child=(path.parent/dependency).resolve()
            if not child.is_relative_to(root) or str(child.relative_to(root)) not in project['files']:
                raise ValueError('undeclared imported module: '+dependency)
    workload = root / project['workload']
    if not workload.resolve().is_relative_to(root) or file_hash(workload) != project['workload_sha256']:
        raise ValueError('frozen project workload changed')
    return root / project['entry'], workload


class Ledger:
    """Atomic single-use split claims, including crashed or failed evaluations.

    Keep this database across runs, or place it in an independent evaluation
    service. A local owner can delete files: this is an auditable protocol, not
    cryptographic protection against a dishonest benchmark operator.
    """
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS claims (dataset TEXT, split TEXT, experiment TEXT, created REAL, PRIMARY KEY(dataset,split))')
            db.execute('CREATE TABLE IF NOT EXISTS events (sequence INTEGER PRIMARY KEY, experiment TEXT, payload TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS exposures (identity TEXT PRIMARY KEY, experiment TEXT)')

    def claim(self, dataset, split, experiment, identities=()):
        if split not in ('validation', 'final'):
            return
        try:
            with sqlite3.connect(self.path) as db:
                db.execute('INSERT INTO claims VALUES (?,?,?,?)', (dataset, split, experiment, time.time()))
                for identifier in sorted(set(identities)):
                    db.execute('INSERT INTO exposures VALUES (?,?)',(identifier,experiment))
        except sqlite3.IntegrityError as error:
            raise ValueError('evaluation split already consumed; promote it to development and register a new holdout') from error

    def event(self, experiment, value):
        with sqlite3.connect(self.path) as db:
            db.execute('INSERT INTO events(experiment,payload) VALUES (?,?)', (experiment, encoded(value).decode()))

    def evaluated(self, dataset, split):
        with sqlite3.connect(self.path) as db:
            return db.execute('SELECT experiment FROM claims WHERE dataset=? AND split=?', (dataset, split)).fetchone()


def fit_ranker(rows, epochs=200):
    """Small deterministic logistic ranker; no LLM fine-tuning or test labels."""
    if not rows or any(r['split'] != 'train' for r in rows):
        raise ValueError('ranker fitting accepts training trajectories only')
    dimensions = len(rows[0]['features'])
    if not 1 <= dimensions <= 64 or any(len(r['features']) != dimensions for r in rows):
        raise ValueError('bounded consistent training features required')
    if any(any(type(x) not in (int, float) or not math.isfinite(x) for x in r['features']) for r in rows):
        raise ValueError('finite ranker features required')
    weights = [0.0] * dimensions
    start = time.perf_counter_ns()
    for _ in range(epochs):
        gradient = [0.0] * dimensions
        for row in rows:
            score = max(-30, min(30, sum(w*x for w, x in zip(weights, row['features']))))
            residual = 1 / (1 + math.exp(-score)) - int(row['useful'])
            for i, x in enumerate(row['features']):
                gradient[i] += residual*x
        weights = [w - .05*(g/len(rows) + .001*w) for w, g in zip(weights, gradient)]
    return dict(schema=1, weights=weights, rows=len(rows), positives=sum(bool(r['useful']) for r in rows),
                training_ns=time.perf_counter_ns()-start, training_sha256=fingerprint(rows), split='train')


def evaluate(rows, *, minimum_gain=.10):
    """Project-blocked comparisons; failed trials and regressions stay visible."""
    results = {}
    for mode in MODES[1:]:
        ratios = []
        regressions = []
        success_gain = 0
        paired = []
        for project in sorted({r['project'] for r in rows}):
            base = [r for r in rows if r['project'] == project and r['mode'] == 'deterministic']
            trial = [r for r in rows if r['project'] == project and r['mode'] == mode]
            if not base or len(base) != len(trial):
                regressions.append(dict(project=project, reason='missing paired trial'))
                continue
            successes = lambda xs: sum(x.get('checked_plan_success', False) for x in xs)
            success_gain += successes(trial) - successes(base)
            if successes(trial) < successes(base):
                regressions.append(dict(project=project, reason='checked-plan success'))
            all_trial = all(r.get('status') == 'checked' and r.get('runtime_ns') for r in trial)
            all_base = all(r.get('status') == 'checked' and r.get('runtime_ns') for r in base)
            if not all_trial:
                paired.append(dict(project=project, baseline_successes=successes(base),candidate_successes=successes(trial),planning_speedup=None))
                if successes(trial)>=successes(base):
                    regressions.append(dict(project=project,reason='candidate failures do not establish nonregressing program quality'))
                continue
            if not all_base:
                paired.append(dict(project=project,baseline_successes=successes(base),candidate_successes=successes(trial),planning_speedup=None))
                if any(r['runtime_ns']>r.get('unoptimized_runtime_ns',0)*1.02 for r in trial):
                    regressions.append(dict(project=project,reason='slower than unchanged source when baseline planning failed'))
                continue
            planning = statistics.median(r['planning_ns'] for r in base) / statistics.median(r['planning_ns'] for r in trial)
            runtime = statistics.median(r['runtime_ns'] for r in base) / statistics.median(r['runtime_ns'] for r in trial)
            paired.append(dict(project=project, planning_speedup=planning, program_speedup=runtime))
            ratios.append(planning)
            if runtime < .98:
                regressions.append(dict(project=project, reason='generated program >2% slower', speedup=runtime))
        rng = random.Random(20261204)
        boot = sorted(math.exp(statistics.mean(math.log(rng.choice(ratios)) for _ in ratios)) for _ in range(2000)) if ratios else []
        interval = [boot[int((len(boot)-1)*q)] for q in (.025, .975)] if boot else None
        speedup = math.exp(statistics.mean(map(math.log, ratios))) if ratios else None
        complete = bool(paired) and len(paired) == len({r['project'] for r in rows})
        gain = success_gain > 0 or (len(ratios)==len(paired) and speedup is not None and speedup >= 1+minimum_gain and interval[0] > 1)
        eligible = complete and not regressions and gain
        results[mode] = dict(paired_projects=paired, project_bootstrap_95=interval,
            planning_geomean_speedup=speedup, checked_success_gain=success_gain,
            regressions=regressions, statistical_gate=eligible)
    return results
