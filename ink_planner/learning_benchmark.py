"""Reproducible four-configuration learning experiment over real Ink compilation.

No fine-tuning entry point is provided. Freeze training/retrieval/model/baseline
selection before a single-use evaluation. Final data is never used by training
or baseline calibration. Failed trials are results, not rows to discard.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

from .learning_protocol import MODES, Ledger, encoded, evaluate, file_hash, fingerprint, fit_ranker, manifest, read, verify_project, write

BASELINES = [dict(id='quick',effort='quick'),dict(id='quick-bounded-semantic',effort='quick',semantic_budget=64),
             dict(id='balanced', effort='balanced'), dict(id='thorough', effort='thorough'),
             dict(id='thorough-parent-exhaustive', effort='thorough', expansion_limit=0)]


def disk_bytes(path):
    logical = allocated = 0
    for file in Path(path).rglob('*'):
        try:
            if file.is_file() and not file.is_symlink():
                stat = file.stat()
                logical += stat.st_size
                allocated += getattr(stat, 'st_blocks', 0)*512
        except (FileNotFoundError,NotADirectoryError):
            # Compiler-owned temporary trees can disappear during a sample.
            continue
    return dict(logical_bytes=logical, allocated_upper_bound_bytes=allocated,
                unique_physical_bytes=None, caveat='APFS/reflink extents may be shared; allocated is not unique physical storage')


def setup(args):
    from ink_knowledge import Store
    from .compiled_planning import code_fingerprint
    data = manifest(args.manifest)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if (output/'environment.json').exists():raise ValueError('experiment already prepared; use a new output directory')
    source = Store(args.knowledge_root)
    if not (source.root/'index.sqlite').is_file():
        raise ValueError('a shared prepared discovery index is required; do not silently exclude its cold setup cost')
    write(output/'base-snapshot.json', source.snapshot)
    write(output/'base-names.json', source.names)
    from .learning_trial import copy_index
    copied=time.perf_counter_ns()
    method=copy_index(source.root/'index.sqlite',output/'base-index.sqlite')
    copy_ns=time.perf_counter_ns()-copied
    budgets = dict(seconds=args.seconds, compiler_requests=args.compiler_requests, workers=2,
        planner_memory_bytes=512_000_000, storage_bytes=args.storage_bytes,
        llm_seconds=min(25, args.seconds*.4), llm_tokens=64000,repeats=args.repeats)
    compiler = args.compiler.resolve()
    model=args.llm_model
    if not model:
        import tomllib
        config=Path.home()/'.codex/config.toml'
        model=tomllib.loads(config.read_text()).get('model') if config.exists() else None
    if not model:raise ValueError('pin --llm-model or configure a default Codex model before preparing the experiment')
    proxy = output/'compiler-proxy'
    meter=Path(__file__).with_name('learning_compiler_meter.c')
    subprocess.run(['cc','-O2','-std=c11',str(meter),'-lsqlite3','-o',str(proxy)],check=True,capture_output=True)
    state = dict(schema=1, manifest=fingerprint(data), compiler=str(compiler), compiler_sha256=file_hash(compiler),
        knowledge_root=str(source.root), knowledge_snapshot=source.snapshot_id, knowledge_names_sha256=file_hash(output/'base-names.json'),
        knowledge_code_root=str(Path(__import__('ink_knowledge').__file__).resolve().parents[1]),
        planner_code=code_fingerprint(), budgets=budgets, seed=20261204,python=sys.version,node=subprocess.check_output(['node','--version'],text=True).strip(),
        llm_model=model,codex_version=subprocess.check_output(['codex','--version'],text=True).strip(),
        meter_sha256=file_hash(proxy),meter_source_sha256=file_hash(meter),
        instrumentation='Shared compiler invocation/stream-request counter; wrapper overhead is included in planning time',
        cold_setup=dict(index_prepared=True, seconds=args.index_setup_seconds,
                        private_index_capture_ns=copy_ns,index_capture_method=method,
                        scope='Shared immutable catalogue/index acquisition; separately reported and amortised, never attributed to one learned mode'))
    write(output/'environment.json', state)
    # Identical native meter bytes in every mode; per-trial paths are env vars.
    write(output/'manifest.json', data)
    print(json.dumps(dict(status='prepared', environment_sha256=fingerprint(state), final_data_opened=False)))


def checked_environment(output):
    from .compiled_planning import code_fingerprint
    env = read(output/'environment.json')
    if file_hash(env['compiler']) != env['compiler_sha256'] or code_fingerprint() != env['planner_code']:
        raise ValueError('compiler or planner/producer code changed; register a new experiment')
    if file_hash(output/'compiler-proxy')!=env['meter_sha256'] or file_hash(Path(__file__).with_name('learning_compiler_meter.c'))!=env['meter_source_sha256']:
        raise ValueError('compiler metering changed')
    if file_hash(output/'base-names.json') != env['knowledge_names_sha256']:
        raise ValueError('captured knowledge aliases changed')
    return env


def measure(compiler, source, package, selected, workload, directory):
    """Independent reference values and fresh-process complete output timing."""
    from .offline_measurements import RUNNER
    phases = read(workload)['phases']
    expected = {}
    for phase, calls in phases.items():
        expected[phase] = []
        for index, call in enumerate(calls):
            args = directory/'reference-args.json'
            write(args, call['args'])
            run = subprocess.run([compiler, 'run', str(source), call['function'], str(args)], capture_output=True, text=True, timeout=60)
            if run.returncode: raise ValueError(run.stderr[-2000:])
            expected[phase].append(dict(call, expected=json.loads(run.stdout)))
    baseline = directory/'unoptimized.mjs'
    run = subprocess.run([compiler, 'build', str(source), '--target', 'javascript', '-o', str(baseline)], capture_output=True, text=True, timeout=60)
    if run.returncode: raise ValueError(run.stderr[-2000:])
    verify = subprocess.run([compiler, 'check-plan', str(source), str(package), '--target', 'javascript'], capture_output=True, text=True, timeout=60)
    if verify.returncode: raise ValueError(verify.stderr[-2000:])
    request = directory/'runtime-request.json'
    write(request, dict(artifacts=[dict(path=str(baseline),measurement='unoptimized'),dict(path=str(selected),measurement='selected')],
                       phases=expected, measurement=dict(rounds=11, minimum_batch_ms=3, maximum_calls_per_sample=1024)))
    processes = []
    for index in range(3):
        value = read(request); value['process_index'] = index; write(request, value)
        result = subprocess.run(['node', str(RUNNER), str(request)], capture_output=True, text=True, timeout=60)
        if result.returncode: raise ValueError(result.stderr[-2000:])
        receipt = json.loads(result.stdout)
        if receipt['rejected'] or {r['measurement'] for r in receipt['rows']} != {'unoptimized','selected'}:
            raise ValueError('generated program rejected by independent output adapter: '+str(receipt['rejected']))
        processes.append(receipt)
    def cost(name):
        return statistics.median(sum(statistics.median(int(n) for n in row['complete_call_ns'])
            for row in receipt['rows'] if row['measurement']==name) for receipt in processes)
    write(directory/'runtime.json', processes)
    return dict(runtime_ns=cost('selected'), unoptimized_runtime_ns=cost('unoptimized'),
                runtime_processes=3, outputs_checked=True,
                runtime_boundary='existing trusted pure-call ABI; complete returned value consumed; independent reference evaluator')


def trial(output, env, project, root, mode, repeat, baseline, split, *, save_training=False):
    checked_environment(output)
    if split in ('validation','final'):
        frozen=read(output/'frozen.json')
        for name,digest in frozen['files'].items():
            if file_hash(output/name)!=digest:raise ValueError('frozen configuration changed between trials: '+name)
    source, workload = verify_project(project, root)
    identity = f"{split}-{project['id']}-{mode}-{baseline['id']}-{repeat}"
    target = output/'trials'/identity
    if target.exists(): raise ValueError('trial already exists; never overwrite failed observations')
    target.mkdir(parents=True)
    (target/'tmp').mkdir()
    started = time.perf_counter_ns()
    quota = env['budgets']
    counter = target/'compiler.sqlite'
    with sqlite3.connect(counter) as db:
        db.execute('CREATE TABLE budget(quota INTEGER,used INTEGER,deadline REAL)')
        db.execute('INSERT INTO budget VALUES(?,0,?)',(quota['compiler_requests'],time.monotonic()+quota['seconds']))
        db.execute('CREATE TABLE requests(command TEXT,created REAL)')
    request = dict(schema=1, mode=mode, project=project['id'], split=split, directory=str(target),
        source=str(source),seed=env['seed']+repeat,knowledge_root=env['knowledge_root'],snapshot=str(output/'base-snapshot.json'),
        names_path=str(output/'base-names.json'), index_path=str(output/'base-index.sqlite'),compiler=env['compiler'],
        budgets=quota, baseline=baseline,llm_model=env['llm_model'],model_path=str(output/'model.json'),retrieval_path=str(output/'retrieval.json'))
    write(target/'request.json', request)
    child = dict(os.environ, INK_BENCH_COMPILER=env['compiler'], INK_BENCH_COUNTER=str(counter),
        INK_BENCH_METER=str(output/'compiler-proxy'),
        INK_BENCH_BASE_STORE=env['knowledge_root'], INK_BENCH_BASE_SNAPSHOT=str(output/'base-snapshot.json'),
        INK_BENCH_PRIVATE_STORE=str(target/'knowledge'),
        TMPDIR=str(target/'tmp'),PYTHONHASHSEED=str(request['seed']),
        PYTHONPATH=os.pathsep.join([str(Path(__file__).with_name('learning_bootstrap')),str(Path(__file__).parents[1]),env['knowledge_code_root'],os.environ.get('PYTHONPATH','')]),
        CARGO_BUILD_JOBS=str(quota['workers']), CARGO_INCREMENTAL='0', CARGO_PROFILE_DEV_DEBUG='0',
        INK_OPTIONAL_EXPERIMENT='1', INK_EXPERIMENT_ESTIMATED_BYTES=str(quota['storage_bytes']))
    row = dict(project=project['id'], families=project['families'], scope=project['scope'], split=split,
        mode=mode, repeat=repeat,seed=request['seed'],baseline=baseline['id'],status='failed',plan_checked=False,checked_plan_success=False)
    deadline=time.monotonic()+quota['seconds'];peak=dict(logical_bytes=0,allocated_upper_bound_bytes=0)
    try:
        with (target/'stderr.log').open('w') as stderr:
            process = subprocess.Popen([sys.executable,'-m','ink_planner.learning_trial',str(target/'request.json')],
                stdout=subprocess.DEVNULL,stderr=stderr,env=child,start_new_session=True)
            try:
                while process.poll() is None:
                    remaining=deadline-time.monotonic()
                    if remaining<=0:raise TimeoutError('complete planning deadline exceeded')
                    try:process.wait(timeout=min(2,remaining))
                    except subprocess.TimeoutExpired:pass
                    observed=disk_bytes(target)
                    for key in peak:peak[key]=max(peak[key],observed[key])
                    if observed['logical_bytes']>quota['storage_bytes']:raise ValueError('observed workspace storage budget exceeded')
            except BaseException:
                if process.poll() is None:os.killpg(process.pid,signal.SIGKILL);process.wait()
                raise
        row['planning_ns'] = time.perf_counter_ns()-started
        row.update(read(target/'worker.json'))
        if process.returncode or row['status']!='checked':
            raise ValueError(row.get('error') or (target/'stderr.log').read_text()[-2000:])
        row['plan_checked']=True
        storage = disk_bytes(target)
        row['storage'] = storage
        if storage['logical_bytes'] > quota['storage_bytes']:
            raise ValueError('trial storage budget exceeded')
        inference = row.get('inference',[])
        row['inference_accounting_complete'] = all(r.get('input_tokens') is not None and r.get('output_tokens') is not None for r in inference)
        if mode=='llm' and not any(r.get('inference_started') for r in inference):
            raise ValueError('LLM configuration did not execute inference')
        if mode=='llm' and not row['inference_accounting_complete']:
            raise ValueError('LLM cost is unknown; trial cannot count as successful')
        row.update(measure(env['compiler'],source,target/'plan.json',target/'selected.mjs',workload,target))
        row.update(status='checked',checked_plan_success=True)
        stats=row.get('policy_stats',{})
        row['mechanism_active']= (mode=='deterministic' or
            (mode=='retrieval' and row.get('retrieval_selected_uses',0)>0) or
            (mode=='ranker' and stats.get('ranker_queries',0)>0 and read(output/'model.json')['positives']>0) or
            (mode=='llm' and row.get('llm_selected_uses',0)>0))
        row['improving_checked_plan'] = row['runtime_ns'] <= .9*row['unoptimized_runtime_ns']
        if save_training:
            row['training_rows'] = read(target/'trace.json')
            row['retrieved'] = read(target/'retrieved.json',maximum=64_000_000)
    except Exception as error:
        row.update(status='failed', error=str(error)[-4000:])
    finally:
        row.setdefault('planning_ns',time.perf_counter_ns()-started)
        with sqlite3.connect(counter) as db:
            row['compiler_requests'] = db.execute('SELECT used FROM budget').fetchone()[0]
            row['compiler_commands'] = dict(db.execute('SELECT command,COUNT(*) FROM requests GROUP BY command'))
        row.setdefault('storage',disk_bytes(target))
        row['sampled_peak_storage']=dict(**peak,sample_interval_seconds=2,true_peak_unknown=True)
        if not row.get('inference') and (target/'llm/usage.json').exists():row['inference']=read(target/'llm/usage.json')
        attempts=target/'attempts.jsonl'
        row['attempt_records']=sum(1 for _ in attempts.open()) if attempts.exists() else 0
        row['total_trial_ns'] = time.perf_counter_ns()-started
        write(target/'result.json',{k:v for k,v in row.items() if k not in ('training_rows','retrieved')})
        # Keep bounded receipts and selected packets, retire private indexes and
        # generated code immediately. Shared source inputs are never deleted.
        shutil.rmtree(target/'knowledge',ignore_errors=True)
        for p in target.glob('*.mjs'):p.unlink()
    return row


def train(args):
    output=args.output.resolve(); env=checked_environment(output); data=read(output/'manifest.json')
    rows=[]; training=[]; objects={}; useful=set(); started=time.perf_counter_ns()
    for project in data['projects']:
        if project['split']!='train':continue
        row=trial(output,env,project,args.projects_root.resolve(),'deterministic',0,BASELINES[1],'train',save_training=True)
        training.extend(r for r in row.pop('training_rows',[]) if r.get('accepted') and 'features'in r)
        retrieved=row.pop('retrieved',{})
        if len(encoded(retrieved))<=4_000_000:
            objects.update(retrieved.get('objects',{}));useful.update(retrieved.get('useful_laws',[]))
        rows.append(row);write(output/'training-results.json',rows)
    write(output/'training-trajectories.json',training)
    model=fit_ranker(training);write(output/'model.json',model)
    write(output/'retrieval.json',dict(schema=1,objects=objects,useful_laws=sorted(useful),split='train'))
    write(output/'training-cost.json',dict(total_ns=time.perf_counter_ns()-started,rows=len(training),positives=model['positives'],
        storage_bytes=sum((output/p).stat().st_size for p in ['training-trajectories.json','model.json','retrieval.json']),
        label='best checked structural descendant, not generated-program runtime',llm_fine_tuning=False))
    print(json.dumps(dict(status='trained',rows=len(training),positives=model['positives'])))


def calibrate(args):
    output=args.output.resolve();env=checked_environment(output);data=read(output/'manifest.json');rows=[]
    for baseline in BASELINES:
        for project in data['projects']:
            if project['split']=='development':
                row=trial(output,env,project,args.projects_root.resolve(),'deterministic',0,baseline,'development')
                rows.append(row);write(output/'baseline-calibration.json',rows)
    candidates=[]
    for baseline in BASELINES:
        group=[r for r in rows if r['baseline']==baseline['id']]
        if group and all(r['status']=='checked' for r in group):
            candidates.append((sum(r['runtime_ns']/r['unoptimized_runtime_ns'] for r in group),
                sum(r['planning_ns'] for r in group),baseline))
    if not candidates:raise ValueError('no existing baseline completed calibration; do not freeze a weakened baseline')
    best=min(candidates,key=lambda r:(r[0],r[1]))[2]
    write(output/'baseline.json',dict(schema=1,selected=best,considered=BASELINES,selection_split='development',
        criterion='complete checked runs; lowest summed project-normalized generated runtime, then complete planning time'))
    print(json.dumps(best))


def freeze(args):
    output=args.output.resolve();env=checked_environment(output)
    files=['environment.json','manifest.json','model.json','retrieval.json','baseline.json','training-cost.json','base-snapshot.json','base-names.json']
    code=[*Path(__file__).parent.glob('learning_*.py'),Path(__file__).with_name('learning_bootstrap')/'sitecustomize.py']
    lock=dict(schema=1,files={p:file_hash(output/p) for p in files},code={p.name:file_hash(p) for p in code},
        compiler_sha256=env['compiler_sha256'],policy='no configuration edits after validation; final is separate and single-use',fine_tuning=False)
    if (output/'frozen.json').exists():raise ValueError('experiment already frozen')
    write(output/'frozen.json',lock);print(fingerprint(lock))


def run_evaluation(args):
    output=args.output.resolve();env=checked_environment(output);lock=read(output/'frozen.json')
    if args.repeats!=env['budgets']['repeats']:raise ValueError('evaluation repetitions were fixed at prepare time')
    for name,digest in lock['files'].items():
        if file_hash(output/name)!=digest:raise ValueError('frozen configuration changed: '+name)
    for name,digest in lock['code'].items():
        path=Path(__file__).parent/name if name!='sitecustomize.py' else Path(__file__).with_name('learning_bootstrap')/name
        if file_hash(path)!=digest:raise ValueError('frozen experiment implementation changed: '+name)
    data=manifest(output/'manifest.json');projects=[p for p in data['projects'] if p['split']==args.split]
    ledger=Ledger(args.ledger);experiment=fingerprint(lock)
    cohort=fingerprint([{k:p[k] for k in ('id','origin_project','families','files','workload_sha256')} for p in projects])
    if args.split=='final' and (not (output/'validation-report.json').exists() or not read(output/'validation-report.json')['acceptance']['passed']):
        raise ValueError('final data remains sealed until the separate whole-project validation gate passes')
    identities=[kind+':'+str(value) for p in projects for kind,values in
        [('project',[p['origin_project']]),('source',list(p['files'].values())),('family',p['families']),('workload',[p['workload_sha256']])] for value in values]
    ledger.claim(cohort,args.split,experiment,identities)
    rows=[];baseline=read(output/'baseline.json')['selected'];rng=random.Random(20261204)
    rng.shuffle(projects)
    for project_index,project in enumerate(projects):
        for repeat in range(args.repeats):
            modes=list(MODES);offset=(project_index+repeat)%len(modes);modes=modes[offset:]+modes[:offset]
            for mode in modes:
                row=trial(output,env,project,args.projects_root.resolve(),mode,repeat,baseline,args.split)
                rows.append(row);ledger.event(experiment,row);write(output/(args.split+'-rows.json'),rows)
                print(json.dumps({k:row[k] for k in ('project','mode','repeat','status','planning_ns')}),flush=True)
    checked_environment(output)
    for name,digest in lock['files'].items():
        if file_hash(output/name)!=digest:raise ValueError('frozen configuration changed during evaluation: '+name)
    result=evaluate(rows)
    for mode,comparison in result.items():
        comparison['mechanism_active']=any(r.get('mechanism_active')for r in rows if r['mode']==mode)
        comparison['statistical_gate'] &= comparison['mechanism_active']
    scope_ok=all(p['scope']=='whole-project' for p in projects) and len(projects)>=3
    complete={r['mode']for r in rows}==set(MODES) and all(len([r for r in rows if r['project']==p['id']and r['mode']==m])==args.repeats for p in projects for m in MODES)
    report=dict(schema=1,experiment=experiment,split=args.split,cohort_sha256=cohort,rows=rows,comparisons=result,
        acceptance=dict(passed=scope_ok and complete and args.repeats>=3 and any(v['statistical_gate'] for v in result.values()),
            all_four_configurations_complete=complete,whole_unseen_projects=scope_ok,
            minimum_projects=3,scope='Published kernels/modules are a pilot and cannot satisfy whole-project acceptance'),
        training_cost=read(output/'training-cost.json'),final_data_opened=args.split=='final',llm_fine_tuning=False)
    write(output/(args.split+'-report.json'),report);print(json.dumps(report['acceptance']))


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    prepare=sub.add_parser('prepare');prepare.add_argument('--manifest',type=Path,required=True);prepare.add_argument('--compiler',type=Path,required=True)
    prepare.add_argument('--knowledge-root',type=Path,required=True);prepare.add_argument('--output',type=Path,required=True)
    prepare.add_argument('--seconds',type=int,default=60);prepare.add_argument('--compiler-requests',type=int,default=2048)
    prepare.add_argument('--storage-bytes',type=int,default=2_000_000_000);prepare.add_argument('--index-setup-seconds',type=float,default=None)
    prepare.add_argument('--llm-model',help='exact model identifier; defaults to the configured Codex model, captured explicitly')
    prepare.add_argument('--repeats',type=int,default=3,help='freeze repetitions before opening evaluation data')
    for name in ('train','calibrate','freeze','evaluate'):
        p=sub.add_parser(name);p.add_argument('--output',type=Path,required=True)
        if name!='freeze':p.add_argument('--projects-root',type=Path,required=True)
        if name=='evaluate':
            p.add_argument('--split',choices=['validation','final'],default='validation');p.add_argument('--ledger',type=Path,required=True);p.add_argument('--repeats',type=int,default=3)
    args=parser.parse_args()
    if args.command=='prepare':
        if not 5<=args.seconds<=600 or not 16<=args.compiler_requests<=100000 or args.storage_bytes<1_000_000 or not 1<=args.repeats<=20:parser.error('bounded experiment budgets required')
        setup(args)
    elif args.command=='train':train(args)
    elif args.command=='calibrate':calibrate(args)
    elif args.command=='freeze':freeze(args)
    else:
        if not 1<=args.repeats<=20:parser.error('repeats must be 1..20')
        try:run_evaluation(args)
        except BaseException as error:
            write(args.output/(args.split+'-aborted.json'),dict(status='aborted',error=str(error)[-4000:],
                acceptance=False,cohort_may_be_consumed=True,policy='consult the durable ledger; failed evaluations do not earn a fresh holdout'))
            raise


if __name__=='__main__':main()
