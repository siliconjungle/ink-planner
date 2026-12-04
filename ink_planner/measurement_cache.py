"""Disposable paired timing cohorts, with fresh emitted-code validation on reuse.

No proof or input-validation result is cached. Exact source, emitted artifacts,
host, transfer boundary, inputs, expected outputs and acquisition controls bind a
cohort. Whole processes/rounds stay together; unrelated timings are never pooled.
"""
import copy
import hashlib
import json
import time
from decimal import Decimal
from pathlib import Path

from ink_knowledge import identity
from .plan_cache import write_hint
from .value_transfer import transfer

SEMANTICS = 'ink-paired-timing-cache-v1'
LIMIT = 16_000_000
LIFETIME = 86400


def binding(source, target, artifacts, phases, controls, processes, workload=None):
    ids = [a['artifact_sha256'] for a in artifacts]
    # Two instances of one artifact have separate import/setup measurements.
    # Keep ordinary acquisition rather than collapsing those instances.
    if not 1 <= len(ids) <= 32 or len(ids) != len(set(ids)):
        return None
    code = {}
    for name in ['measurement_cache.py', 'offline_measurements.py',
                 'process_measurements.py', 'measurement_context.py',
                 'value_transfer.py', 'value_transfer.mjs']:
        code[name] = hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
    return dict(semantics=SEMANTICS, source=source, target=target,
                artifacts=[ids[0], *sorted(ids[1:])],
                phases=identity(transfer(phases)), phase_names=list(phases),
                phase_calls={p:len(rows)for p,rows in phases.items()}, workload=workload, controls=controls,
                processes=processes, acquisition_code=code)


def _map(report, names):
    result = copy.deepcopy(report)
    for field in ['rows', 'module_load', 'rejected']:
        for row in result[field]:
            row['measurement'] = names[row['measurement']]
    return result


def validate(report, bound):
    processes = bound['processes']
    if type(processes) is not int or not 1 <= processes <= 8:
        raise ValueError('timing cohort processes')
    if (not isinstance(report, dict) or set(report) != {'schema','processes','input_fingerprints','rejected','rows','module_load'}
            or type(report.get('schema')) is not int or report.get('schema') != 1
            or type(report.get('processes')) is not int
            or report.get('processes') != processes or report.get('rejected') != []):
        raise ValueError('incomplete timing cohort')
    artifacts = set(bound['artifacts'])
    fingerprints = report.get('input_fingerprints')
    if (not isinstance(fingerprints, list) or not 1 <= len(fingerprints) <= 512
            or fingerprints != sorted(set(fingerprints))
            or any(not isinstance(x, str) or len(x) != 64
                   or any(c not in '0123456789abcdef' for c in x) for x in fingerprints)):
        raise ValueError('timing cohort input identities')
    rows = report.get('rows')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 32 * 64 * 8:
        raise ValueError('timing cohort row budget')
    seen = set(); phases = set(); rounds = {}
    for row in rows:
        if set(row) != {'measurement','process','phase','complete_call_ns','peak_rss_bytes','calls_per_sample','phase_calls'}:
            raise ValueError('timing cohort row schema')
        plan, process, phase = row['measurement'], row['process'], row['phase']
        if plan not in artifacts or type(process) is not int or not 0 <= process < processes:
            raise ValueError('timing cohort identity')
        if not isinstance(phase, str) or not 1 <= len(phase) <= 128:
            raise ValueError('timing cohort phase')
        if (type(row['phase_calls']) is not int or row['phase_calls'] != bound['phase_calls'].get(phase)
                or type(row['calls_per_sample']) is not int
                or not 1 <= row['calls_per_sample'] <= bound['controls'].get('maximum_calls_per_sample',1024)):
            raise ValueError('timing cohort call counts')
        key = plan, process, phase
        if key in seen:
            raise ValueError('duplicate timing cohort row')
        seen.add(key); phases.add(phase)
        samples = row['complete_call_ns']
        if (not isinstance(samples, list) or not 9 <= len(samples) <= 64
                or any(not isinstance(x, str) or not x.isascii() or not x.isdigit()
                       or len(x) > 20 or not 0 < int(x) <= 9_007_199_254_740_991 for x in samples)):
            raise ValueError('timing cohort samples')
        lengths = rounds.setdefault((process, phase), len(samples))
        if lengths != len(samples):
            raise ValueError('unpaired timing cohort rounds')
        peak = row.get('peak_rss_bytes')
        if type(peak) is not int or not 0 < peak <= 9_007_199_254_740_991:
            raise ValueError('timing cohort memory')
    if phases != set(bound['phase_names']) or len(phases) > 64 or seen != {(a, p, f) for a in artifacts
                                    for p in range(processes) for f in phases}:
        raise ValueError('missing timing cohort phase')
    loads = report.get('module_load')
    if not isinstance(loads, list) or len(loads) != len(artifacts) * processes:
        raise ValueError('missing timing cohort setup')
    setup = set()
    for row in loads:
        if set(row) != {'measurement','process','module_load_ms','validation_ms'}:
            raise ValueError('timing cohort setup schema')
        key = row['measurement'], row['process']
        if key in setup or key[0] not in artifacts or type(key[1]) is not int or not 0 <= key[1] < processes:
            raise ValueError('timing cohort setup identity')
        setup.add(key)
        for field in ['module_load_ms', 'validation_ms']:
            value = row[field]
            if not isinstance(value, str) or len(value) > 64:
                raise ValueError('timing cohort setup cost')
            cost = Decimal(value)
            if not cost.is_finite() or not 0 <= cost <= 600_000:
                raise ValueError('timing cohort setup cost')


def load(root, bound, artifacts):
    if bound is None:
        return None
    key = identity(bound)
    try:
        with (Path(root) / 'measurement-cache' / (key + '.json')).open('rb') as file:
            raw = file.read(LIMIT + 1)
        if len(raw) > LIMIT:
            return None
        value = json.loads(raw)
        if (value['semantics'] != SEMANTICS or value['binding'] != bound
                or type(value['created_unix']) is not int
                or not 0 <= time.time() - value['created_unix'] <= LIFETIME):
            return None
        validate(value['report'], bound)
        report = _map(value['report'], {a['artifact_sha256']: a['measurement'] for a in artifacts})
        return report, dict(hit=True, key=key, created_unix=value['created_unix'],
                            scope='Historical paired timing cohort; fresh source/oracles, emission and complete output validation required')
    except (OSError, ValueError, KeyError, TypeError, RecursionError, ArithmeticError):
        return None


def save(root, bound, artifacts, report):
    if bound is None:
        return None
    try:
        normalized = _map(report, {a['measurement']: a['artifact_sha256'] for a in artifacts})
        validate(normalized, bound)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return None  # Errors/rejections and incomplete acquisitions retry normally.
    value = dict(semantics=SEMANTICS, binding=bound, created_unix=int(time.time()), report=normalized)
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    if len(raw) > LIMIT:
        return None
    return write_hint(Path(root) / 'measurement-cache', identity(bound), raw, 16)
