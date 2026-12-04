"""One complete real compiled-planner invocation in an owned private publication."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

from .learning_protocol import fingerprint, read, write


def copy_index(old, target):
    old,target=Path(old),Path(target)
    if not old.is_file():raise ValueError('prepare the shared discovery index before running')
    with sqlite3.connect(old.as_uri()+'?mode=ro', uri=True) as db:
        db.execute('BEGIN')
        db.execute('SELECT COUNT(*) FROM snapshots').fetchone()
        result = subprocess.run(['cp', '-c', str(old), str(target)], capture_output=True) if sys.platform == 'darwin' else None
        if result is None or result.returncode:
            with sqlite3.connect(target) as destination:db.backup(destination)
            method='sqlite-consistent-backup'
        else:method='independent-apfs-cow-clone'
        db.rollback()
    target.chmod(0o644)
    return method


def private_store(base, directory, snapshot, names, retrieval, index):
    from ink_knowledge import Store
    source = Store(base, snapshot)
    # Only small authenticated membership/publication metadata is materialised.
    # Proof bodies remain in the immutable read-through base store.
    store = Store._publish_ids(directory, source.members(), names, 64)
    if store.snapshot != source.snapshot:
        raise ValueError('private publication must preserve the exact baseline snapshot')
    copy_index(index,Path(directory)/'index.sqlite')
    if retrieval and retrieval.get('objects'):
        store = store.extend(retrieval['objects'].values())
    return store


def main():
    request = read(sys.argv[1])
    directory = Path(request['directory'])
    trace = []
    providers = []
    started = time.perf_counter_ns()
    try:
        import random
        random.seed(request['seed'])
        from .compiled_planning import code_fingerprint
        environment=read(directory.parents[1]/'environment.json')
        if code_fingerprint()!=environment['planner_code']:
            raise ValueError('experiment implementation changed before worker startup')
        if request['mode'] != 'deterministic':
            request['retrieval'] = read(request['retrieval_path'])
        if request['mode'] in ('ranker', 'llm'):
            request['model'] = read(request['model_path'])
        private_store(request['knowledge_root'], directory/'knowledge', request['snapshot'], read(request['names_path']), request.get('retrieval'),request['index_path'])
        from .learning_policies import install
        trace, providers = install(request, directory)
        from .compiled_planning import main as plan
        quota = request['budgets']
        seconds = max(1, int(quota['seconds']*.45))
        output = directory/'plan.json'
        arguments = ['ink-compile-plan', '--compiler', request['compiler'], '--source', request['source'],
            '--knowledge-root', str(directory/'knowledge'), '--target', 'javascript',
            '--planning-effort', request['baseline']['effort'], '--budget', str(quota['compiler_requests']),
            '--time-seconds', str(seconds), '--semantic-seconds', str(seconds),
            '--semantic-budget', str(request['baseline'].get('semantic_budget',quota['compiler_requests'])), '--recipe-workers', str(quota['workers']),
            '--measure-timeout', str(max(1,min(120,int(quota['seconds']*.35)))), '--measure-processes','3',
            '--proposal-timeout', str(seconds), '--check-timeout', str(seconds),
            '--memory-bytes', str(quota['planner_memory_bytes']), '--cache', 'off',
            '--emit', str(directory/'selected.mjs'), '-o', str(output)]
        if request['baseline'].get('expansion_limit') is not None:
            arguments += ['--expansion-limit', str(request['baseline']['expansion_limit'])]
        sys.argv = arguments
        with (directory/'planner.stdout').open('w') as stdout, contextlib.redirect_stdout(stdout):
            plan()
        package = read(output, maximum=128_000_000)
        admitted=[r for r in trace if r.get('accepted')]
        winner = min(admitted,key=lambda r:r['default_priority'])['step_ids'] if admitted else []
        for row in trace:
            ids = row['step_ids']
            row['useful'] = row['accepted'] and bool(ids) and ids == winner[:len(ids)]
            row['label_basis']='ancestor of the lowest structural-cost freshly checked state; not a runtime label'
            row['split'] = request['split']
            row['project'] = request['project']
        write(directory/'trace.json', trace)
        from ink_knowledge.implementation_candidates import proof_views
        from .learning_policies import law_ids
        objects = {}
        hint_package=read(directory/'best-checked-plan.json',maximum=128_000_000)
        for view in proof_views(hint_package):
            if view: objects.update(view['objects'])
        write(directory/'retrieved.json', dict(schema=1, objects=objects, useful_laws=sorted(law_ids(hint_package)),
            utility='lowest freshly checked structural cost in training; not a runtime-profitability fact'))
        used=law_ids(package);stats=request['policy_stats']
        write(directory/'worker.json', dict(status='checked', selected_steps=len(package['steps']),
            worker_ns=time.perf_counter_ns()-started, inference=[r for p in providers for r in p.receipts],policy_stats=stats,
            retrieval_selected_uses=len(used&set((request.get('retrieval')or{}).get('useful_laws',[]))),
            llm_selected_uses=len(used&set(stats['llm_checked']))))
    except BaseException as error:
        write(directory/'trace.json', trace)
        write(directory/'worker.json', dict(status='failed', error=str(error)[-4000:],
            worker_ns=time.perf_counter_ns()-started, inference=[r for p in providers for r in p.receipts]))
        raise


if __name__ == '__main__':
    main()
