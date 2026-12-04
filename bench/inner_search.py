#!/usr/bin/env python3
"""Paired complete-command evaluation on the unchanged published held-out corpus.

Run with the planner and knowledge packages on PYTHONPATH. Timings include Python
startup, model preparation, discovery, checker processes and final plan replay.
Source-to-core export is identical and outside the planning interval. No target
runtime claim follows from structural plan costs. Outputs contain small receipts;
temporary candidate stores are owned and removed by the ordinary planner CLI.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def summary(rows):
    modes = sorted({row['mode'] for row in rows} - {'baseline'})
    result = {}
    for mode in modes:
        ratios = []
        quality = True
        active = 0
        for program in sorted({row['program'] for row in rows}):
            ordinary = [r for r in rows if r['program'] == program and r['mode'] == 'baseline']
            trial = [r for r in rows if r['program'] == program and r['mode'] == mode]
            if any(r['status'] != 'checked' for r in ordinary + trial) or not ordinary or not trial:
                quality = False
                continue
            quality &= all(r['selected_cost'] <= min(x['selected_cost'] for x in ordinary) for r in trial)
            ratios.append(statistics.median(r['elapsed_ns'] for r in ordinary) /
                          statistics.median(r['elapsed_ns'] for r in trial))
            active += sum(r.get('advice_queries', 0) if mode == 'advice' else r.get('support_uses', 0) for r in trial)
        rng = random.Random(20261204)
        boots = sorted(math.exp(sum(math.log(rng.choice(ratios)) for _ in ratios) / len(ratios))
                       for _ in range(2000)) if ratios else [0.0]
        gain = math.exp(sum(map(math.log, ratios)) / len(ratios)) if ratios else 0.0
        interval = [boots[int((len(boots)-1)*p)] for p in (0.025, 0.975)]
        result[mode] = dict(geomean_speedup=gain, bootstrap_95=interval,
            no_worse_checked_quality=bool(quality), active_uses=active,
            merge_gate=bool(quality and active and gain >= 1.10 and interval[0] > 1.0),
            gate='Every held-out plan checks with no worse structural cost; active mechanism; >=10% complete-command geometric-mean gain; 95% program-bootstrap lower bound >1')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler', type=Path, required=True)
    p.add_argument('--distribution', type=Path, required=True)
    p.add_argument('--knowledge', type=Path, required=True)
    p.add_argument('--support-view', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--repeats', type=int, default=3)
    args = p.parse_args()
    if not 1 <= args.repeats <= 20:
        p.error('repeats must be 1..20')
    args.output.mkdir(parents=True, exist_ok=True)
    corpus_dir = args.distribution / 'bench/planning-corpus'
    manifest = json.loads((corpus_dir / 'corpus.json').read_text())
    programs = [r for r in manifest['programs'] if r['split'] == 'heldout']
    compiler = args.compiler.resolve()
    compiler_hash = digest(compiler)
    planner=Path(__file__).resolve().parents[1]/'ink_planner'
    source_hashes={name:digest(planner/name)for name in ('semantic_search.py','inner_advice.py')}
    support = json.loads(args.support_view.read_text())
    support_roots = set(support['roots'])
    rows = []
    for entry in programs:
        source = corpus_dir / entry['source']
        if digest(source) != entry['sha256']:
            raise ValueError('frozen corpus source changed: ' + entry['name'])
        core = args.output / (entry['name'] + '.core.json')
        exported = subprocess.run([compiler, 'emit-core', source, '-o', core], capture_output=True, text=True)
        if exported.returncode:
            rows.extend(dict(program=entry['name'], mode=mode, status='source-export-failed', error=exported.stderr[-2000:])
                        for mode in ('baseline', 'advice', 'bridges'))
            continue
        for repeat in range(args.repeats):
            modes = ['baseline', 'advice', 'bridges']
            modes = modes[repeat % 3:] + modes[:repeat % 3]
            for mode in modes:
                selection = args.output / (entry['name'] + '-' + mode + '.selection.json')
                command = [sys.executable, '-c', 'from ink_planner.semantic_search import main; main()',
                    '--compiler', str(compiler), '--core', str(core),
                    '--snapshot', str(args.knowledge / 'store/snapshot.json'),
                    '--knowledge-root', str(args.knowledge), '--budget', '16', '--width', '2',
                    '--rounds', '4', '--time-seconds', '30', '--compact-output', '-o', str(selection)]
                if mode == 'advice':
                    command.append('--inner-advice')
                if mode == 'bridges':
                    command += ['--support-view', str(args.support_view)]
                started = time.perf_counter_ns()
                run = subprocess.run(command, capture_output=True, text=True, timeout=90)
                elapsed = time.perf_counter_ns() - started
                row = dict(program=entry['name'], source_sha256=entry['sha256'], mode=mode,
                    repeat=repeat, elapsed_ns=elapsed, status='failed', error=run.stderr[-2000:])
                if run.returncode == 0:
                    receipt = json.loads(run.stdout)
                    packet = json.loads(selection.read_text())
                    row.update(status='checked', selected_cost=receipt['selected_cost'],
                        initial_cost=receipt['initial_cost'], attempts=receipt['attempts'],
                        advice_queries=receipt.get('inner_advice', {}).get('queries', 0),
                        support_uses=sum(s['law'] in support_roots for s in packet['applications']))
                rows.append(row)
                (args.output / 'samples.json').write_text(json.dumps(rows, indent=2) + '\n')
                print(json.dumps({n: row[n] for n in ('program', 'mode', 'repeat', 'status', 'elapsed_ns')}), flush=True)
    if digest(compiler) != compiler_hash:
        raise ValueError('compiler changed during measurement')
    if any(digest(planner/name)!=value for name,value in source_hashes.items()):
        raise ValueError('planner changed during measurement')
    report = dict(schema=1, compiler_sha256=compiler_hash,
        corpus_sha256=digest(corpus_dir / 'corpus.json'), support_sha256=digest(args.support_view),
        python=sys.version,planner_source_sha256=source_hashes,
        repeats=args.repeats, programs=len(programs), results=summary(rows), rows=rows,
        scope='Fixed nine-project held-out compiler kernels; full semantic planner command; no generated-program runtime speedup claim')
    (args.output / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report['results']), flush=True)


if __name__ == '__main__':
    main()
