"""Recursive offline search over checked, typed implementation states.

All knowledge families can propose edges after every admitted state. A new source
image invalidates stale representations/properties in the independent checker.
Search estimates and memo identities are untrusted; emitted plans replay proofs.
"""
import argparse, atexit, copy, hashlib, heapq, json, os, select, shutil, subprocess, sys, tempfile, time
from collections import deque
from pathlib import Path
from ink_knowledge import Store, canonical, identity
from ink_knowledge.recipes import load, indexed_coverage
from ink_knowledge.implementation_candidates import candidate_entry, proof_views
from .implementation_selection import measurement_id
from .representation_selection import rank

SEMANTICS='ink-compiled-plan-v1'
class CheckerBudgetError(ValueError):
    """A candidate was not checked; this is not an admission rejection."""

# Explicit command-line budgets override these named, bounded offline efforts.
EFFORTS={
    'quick':dict(expansion_limit=8,budget=2048,state_limit=32,time_seconds=8,semantic_budget=2048,semantic_seconds=8,proposal_timeout=8),
    'balanced':dict(expansion_limit=32,budget=32768,state_limit=512,time_seconds=60,semantic_budget=8192,semantic_seconds=30,proposal_timeout=60),
    'thorough':dict(expansion_limit=128,budget=131072,state_limit=4096,time_seconds=300,semantic_budget=32768,semantic_seconds=120,proposal_timeout=180),
}

def effort_options(args):
    for name,value in EFFORTS[args.planning_effort].items():
        if getattr(args,name) is None:setattr(args,name,value)
    return args

def workload_frequencies(spec):
    """Price called entry points, including histories and encoded pure calls."""
    counts={}
    for phase,rows in spec['phases'].items():
        if spec.get('schema',1)==2:
            calls=rows.get('calls',[]) if rows.get('kind')=='history' else []
            names=[('action:' if call['call']!='__read' else 'call:')+call['call'] for call in calls]
        else:
            names=['call:'+row['function'] for row in rows]
        for name in names:
            counts[name]=counts.get(name,0)+spec['profile'][phase]
    return counts

def structural_priority(core,frequencies,prices):
    """Unmeasured exploration hypothesis, never a profitability verdict.

    Price reachable helpers for the supplied entry workload. New unused helper
    definitions should not penalise a conservative extension. Collection-bearing
    immutable arguments suggest potential copying; native measurement decides
    whether it actually matters for the target and ownership schedule.
    """
    program=core['program'];records=program.get('records',{})
    functions={f['name']:f for f in [*program.get('functions',[]),*program.get('actions',[])]}
    def collections(ty,active=frozenset()):
        if isinstance(ty,str):return int(ty in {'String','Int'})
        if not isinstance(ty,dict):return 0
        if set(ty)&{'Buffer','Map','Table'}:return None
        if 'Named'in ty:
            name=ty['Named']
            if name in active or len(active)>=64:return 0
            values=[collections(t,active|{name})for _,t in records.get(name,[])]
            return None if None in values else sum(values)
        values=[collections(t,active)for t in (ty.get('Result',[])if 'Result'in ty else [next(iter(ty.values()))])]
        return None if None in values else sum(values)+int('List'in ty)
    parameters={name:[collections(t)or 0 for _,t in f['params']]for name,f in functions.items()}
    costs={};callees={}
    for name,function in functions.items():
        score=0;targets=set();pending=[function.get('body',{})]
        while pending:
            node=pending.pop()
            if isinstance(node,dict):
                if 'Method'in node:score+=prices.get('method:'+node['Method'][1],prices.get('estimate:collection',40))
                if 'Call'in node:
                    called,args=node['Call'];score+=prices.get('call:'+called,prices.get('estimate:scalar',1))
                    if called in functions:
                        targets.add(called)
                        score+=sum(count for count,arg in zip(parameters[called],args)
                            if isinstance(arg,dict)and set(arg)&{'Var','Field'})*prices.get('estimate:immutable_collection_argument',0)
                if node.get('Var')in functions:targets.add(node['Var'])
                pending.extend(node.values())
            elif isinstance(node,list):pending.extend(node)
        costs[name]=score;callees[name]=targets
    roots={name:frequencies.get(('action:'if 'kind'in f else'call:')+name,0)for name,f in functions.items()}
    roots={name:weight for name,weight in roots.items()if weight>0}
    if not roots:return sum(costs.values())
    weights={}
    for name,weight in roots.items():
        seen=set();pending=[name]
        while pending:
            called=pending.pop()
            if called in seen:continue
            seen.add(called);weights[called]=weights.get(called,0)+weight
            pending.extend(callees[called])
    return sum(costs[name]*weight for name,weight in weights.items())

def code_fingerprint():
    import ink_knowledge,producers
    roots=[('knowledge',Path(ink_knowledge.__file__).parent),('producers',Path(producers.__file__).parent),('planner',Path(__file__).parent)]
    # Installed authoring resources can change proposals without changing a
    # Python module or database snapshot. Bind those bytes to cache/cost reuse.
    authoring=Path(ink_knowledge.__file__).parent.parent
    roots.extend((name,authoring/name)for name in ['libraries','research/general-laws','research/verified-kernel'])
    return identity({label+'/'+str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
        for label,root in roots for p in sorted(root.rglob('*'))if p.suffix in {'.py','.json','.gz','.mjs','.rs','.txt','.ink','.lean'}and p.is_file()})


def protocol_identity(plan):
    if plan and plan.get('compact_commits') is None:plan={k:v for k,v in plan.items()if k!='compact_commits'}
    if plan and set(plan)<= {'schema','semantics','input_core_sha256','actions','direct_reads','output_publication','snapshot_rows','event_columns','event_runs','inline_maintenance','compact_commits','columns'} and plan.get('semantics')=='ink-state-protocol-v1' and not any(plan.get(k)for k in ['actions','direct_reads','output_publication','snapshot_rows','event_columns','event_runs','inline_maintenance','compact_commits','columns']):
        return None
    return plan

def fingerprint(state):
    facts=set()
    for package in state.get('properties',[]):
        for fact in package['facts']:
            facts.add(identity({k:v for k,v in fact.items()if k!='proof'}))
    key=dict(source=state['source'],representation=(state.get('representation')or{}).get('representation'),
        definitions=state.get('definition_choices')or{},physical=state.get('physical'),maintained=state.get('maintained'),protocol=protocol_identity(state.get('protocol')),route=state.get('route'),resources=state.get('resources'),properties=sorted(facts))
    if state.get('relations')is not None:key['relations']=state['relations']
    return identity(key)

def explore(initial,expand,check,priority,budget=16384,state_limit=4096,time_seconds=3600,memory_bytes=512_000_000,expansion_limit=32,priority_epoch=None):
    """The callback boundary admits complete proof chains, never hash equality.
    Invalid proofs do not mark their prospective target state as visited.
    """
    # Bound each parent, not just the total state count. Otherwise one prolific
    # family can fill the entire frontier before a single child is expanded.
    # This only allocates search effort: every edge still replays its full chain.
    # Zero requests exhaustive per-parent enumeration (the previous policy).
    if type(expansion_limit) is not int or not 0<=expansion_limit<=1_000_000:
        raise ValueError('invalid per-state expansion budget')
    truncated=[];expanded=0;priority_rebuilds=0
    started=time.monotonic();first=check(initial)
    states={fingerprint(first):(initial,first)};agenda=[];serial=0;attempts=0;edges=[];rejections=[];retained=len(canonical(initial))+len(canonical(first))
    heapq.heappush(agenda,(priority(first),serial,fingerprint(first)))
    epoch=priority_epoch()if priority_epoch else None
    stopped=None;unchecked_checks=0;memory_deferred=0
    while agenda:
        if time.monotonic()-started>=time_seconds:stopped='time';break
        _,_,parent=heapq.heappop(agenda);package,state=states[parent]
        expansion=expand(state,states);expanded+=1;parent_attempts=0
        try:
            for proposal in expansion:
                if time.monotonic()-started>=time_seconds:stopped='time';break
                if attempts>=budget:stopped='proof-attempts';break
                if proposal.get('status')=='search-limit':stopped=proposal['reason'];break
                if proposal.get('status')!='proposal':continue
                steps=proposal.get('steps',[proposal.get('step')])
                if not steps or any(step is None for step in steps):continue
                if expansion_limit and parent_attempts>=expansion_limit:
                    truncated.append(dict(state=parent,attempts=parent_attempts,reason='per-state expansion budget'))
                    break
                candidate=copy.deepcopy(package);candidate['steps'].extend(steps)
                attempts+=1;parent_attempts+=1
                try:checked=check(candidate)
                except (ValueError,OSError,subprocess.TimeoutExpired)as error:
                    limited=isinstance(error,(CheckerBudgetError,subprocess.TimeoutExpired))
                    unchecked_checks+=int(limited)
                    rejections.append(dict(parent=parent,recipe=proposal.get('recipe'),label=proposal.get('label'),reason=str(error)[-2000:],gate='checker-budget'if limited else'admission'));continue
                child=fingerprint(checked)
                edges.append(dict(source=parent,target=child,step=identity(steps),kinds=[step['kind']for step in steps],recipe=proposal.get('recipe')))
                if child in states:continue
                size=len(canonical(candidate))+len(canonical(checked))
                if len(states)>=state_limit:
                    stopped='states';break
                if retained+size>memory_bytes:
                    # A large valid chain does not exhaust capacity for every
                    # other candidate. Do not visit its target: a shorter chain
                    # to the same checked state may still fit later.
                    memory_deferred+=1
                    continue
                retained+=size;states[child]=(candidate,checked);serial+=1
                score=priority(checked)
                if priority_epoch and priority_epoch()!=epoch:
                    # A failed optional goal must not mix old goal scores with
                    # structural fallback scores in the pending frontier.
                    epoch=priority_epoch();priority_rebuilds+=1
                    agenda[:]=[(priority(states[key][1]),order,key)for _,order,key in agenda]
                    heapq.heapify(agenda)
                heapq.heappush(agenda,(score,serial,child))
        finally:
            if hasattr(expansion,'close'):expansion.close()
        if stopped:break
    return states,dict(attempts=attempts,admitted_states=len(states),edges=edges,rejected=rejections,
        stop_reason=stopped or('memory'if memory_deferred else'checker-time'if unchecked_checks else'expansion-budget'if truncated else'fixed-point'),unchecked_checks=unchecked_checks,memory_deferred=memory_deferred,remaining=len(agenda),retained_bytes=retained,
        expanded_states=expanded,expansion_limit=expansion_limit,truncated_expansions=truncated,priority_rebuilds=priority_rebuilds,
        elapsed_seconds=str(time.monotonic()-started),scope='Exact typed states and checked edges; bounded compilation, no runtime optimisation probes')

class Planner:
    def __init__(self,compiler,original,root,directory,recipes,registry_digest,options):
        self.compiler,self.original,self.root,self.directory=compiler,original,root,directory
        self.recipes,self.registry_digest,self.options=recipes,registry_digest,options
        self.snapshot=Store(root,getattr(options,'snapshot',None)).snapshot_id
        self.compiler_hash=hashlib.sha256(compiler.read_bytes()).hexdigest();self.notes=[];self.models={};self.admissions={};self.serial=0
        self.recipe_dispatches={}
        # Conservative extensions add helpers, not new caller entry points.
        # With no observed workload, keep the original source roots fixed;
        # reachable new helpers still contribute their ordinary search price.
        program=json.loads(original.read_bytes())['program']
        self.default_frequencies={**{'call:'+f['name']:1 for f in program.get('functions',[])},
                                  **{'action:'+a['name']:1 for a in program.get('actions',[])}}
        self.session=None;self.reused_steps=0;self.recipe_cache_hits=0;atexit.register(self.close)
        self.deadline=time.monotonic()+getattr(options,"time_seconds",getattr(options,"planning_seconds",3600))
        self.code_hash=code_fingerprint()
        self.search_goal=None
        if getattr(options,'search_goal',None):
            from .search_goal import SearchGoal
            self.search_goal=SearchGoal(compiler,options.search_goal.resolve(),options.search_goal_context.resolve(),
                options.search_goal_entry,directory,core=options.search_goal_core,revision=options.search_goal_revision,
                timeout=options.search_goal_timeout,compile_timeout=options.check_timeout,
                memory_mb=options.search_goal_memory_mb,input_bytes=options.search_goal_input_bytes,node=options.search_goal_node,
                context_wire=options.search_goal_context_wire)
    def invoke(self,*args,timeout=None):
        result=subprocess.run([str(self.compiler),*map(str,args)],capture_output=True,text=True,timeout=timeout or self.options.check_timeout)
        if result.returncode:raise ValueError(result.stderr[-3000:])
        return json.loads(result.stdout) if result.stdout.lstrip().startswith(('{','[')) else result.stdout
    def close(self):
        if getattr(self,'search_goal',None)is not None:self.search_goal.close()
        self.close_checker()
    def close_checker(self):
        if self.session is not None:
            session=self.session;self.session=None
            session.kill();session.wait();session.stdin.close();session.stdout.close();
            if session.stderr is not None:session.stderr.close()
    def receive(self,deadline=None):
        deadline=deadline or time.monotonic()+self.options.check_timeout
        buffer=getattr(self,'response_buffer',bytearray())
        self.response_buffer=buffer
        while True:
            at=buffer.find(b'\n')
            if at>=0:
                line=bytes(buffer[:at]);del buffer[:at+1]
                return json.loads(line)
            remaining=deadline-time.monotonic()
            if remaining<=0 or not select.select([self.session.stdout],[],[],remaining)[0]:
                self.close_checker();raise CheckerBudgetError('plan checker process time budget')
            chunk=os.read(self.session.stdout.fileno(),65536)
            if not chunk or len(buffer)+len(chunk)>128_000_000:
                self.close_checker();raise ValueError('plan checker response byte budget')
            buffer.extend(chunk)
    def send(self,payload,deadline):
        fd=self.session.stdin.fileno();os.set_blocking(fd,False);offset=0
        while offset<len(payload):
            remaining=deadline-time.monotonic()
            if remaining<=0 or not select.select([],[fd],[],remaining)[1]:
                self.close_checker();raise CheckerBudgetError('plan checker process time budget')
            try:offset+=os.write(fd,payload[offset:offset+65536])
            except BlockingIOError:continue
            except BrokenPipeError:
                self.close_checker();raise ValueError('plan checker input closed')
    def check(self,package):
        key=identity(dict(compiler=self.compiler_hash,package=package))
        if key in self.admissions:return self.admissions[key]
        if self.session is None:
            self.session=subprocess.Popen([str(self.compiler),'plan-session',str(self.original),'--target',self.options.target],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            self.response_buffer=bytearray()
            if not self.receive().get('ready'):self.close();raise ValueError('plan checker not ready')
        deadline=time.monotonic()+self.options.check_timeout
        self.send(canonical(package)+b'\n',deadline)
        receipt=self.receive(deadline)
        if receipt.get('error'):raise ValueError(receipt['error'])
        if receipt.get('status')!='checked'or receipt.get('request_sha256',receipt.get('plan_sha256'))!=identity(package):raise ValueError('plan checker binding mismatch')
        self.reused_steps+=receipt.get('reused_steps',0)
        state=receipt['state'];state['capability']=receipt.get('capability')or dict(emittable=True);self.admissions[key]=state
        if len(self.admissions)>128:self.admissions.pop(next(iter(self.admissions)))
        return state
    def model(self,state):
        if state['source']not in self.models:
            core=self.directory/(state['source']+'.core.json');core.write_bytes(canonical(state['core'])+b'\n')
            model=self.directory/(state['source']+'.model.json');self.invoke('emit-action-model',core,'--core','-o',model)
            value=json.loads(model.read_bytes())
            if value['source']!=state['source']:raise ValueError('proposal model source mismatch')
            self.models[state['source']]=value
        return self.models[state['source']]
    def expand(self,state,states):
        try:model=self.model(state)
        except (ValueError,subprocess.TimeoutExpired)as error:
            # Pure rewrites/routing/physical candidates do not require an action
            # projection. Unsupported state correspondence is reported explicitly.
            model=None;self.notes.append(dict(source=state['source'],recipe='action-projection',status='declined',reason=str(error)))
        pool={r['representation']:r for _,s in states.values()if s['source']==state['source']and(r:=s.get('representation'))}
        context=dict(state,compiler=str(self.compiler),python=sys.executable,knowledge_root=str(self.root),model=model,
            frequencies=getattr(self.options,'observed_frequencies',{}),
            usage_profile=getattr(self.options,'observed_resources',None),knowledge_snapshot=self.snapshot,representation_pool=list(pool.values()),emit_target=self.options.target,check_timeout=self.options.check_timeout,
            proposal_timeout=self.options.proposal_timeout,semantic_budget=self.options.semantic_budget,
            semantic_rounds=self.options.semantic_rounds,candidate_limit=self.options.candidate_limit)
        context['semantic_seconds']=getattr(self.options,'semantic_seconds',600)
        path=self.directory/('context-'+identity(context)+'.json');path.write_bytes(canonical(context)+b'\n')
        jobs=[];counts={};headers=set();invalid=set();proposal_bytes=0;complete=set()
        environment=dict(os.environ,INK_COMPILER=str(self.compiler),PYTHONPATH=os.pathsep.join([str(self.root),str(Path(__file__).parents[1]),os.environ.get('PYTHONPATH','')]))
        for recipe in self.recipes:
            missing=[name for name in recipe.get('requires',[])if context.get(name)is None]
            if missing:
                self.notes.append(dict(source=state['source'],recipe=recipe['id'],status='declined',reason='missing inputs: '+','.join(missing)));continue
            key=identity(dict(recipe=recipe,source=state['source'],compiler=self.compiler_hash,code=self.code_hash,snapshot=self.snapshot,target=self.options.target,
                inputs={k:context.get(k)for k in recipe.get('inputs',context.keys())},
                budgets={k:context.get(k)for k in ['check_timeout','proposal_timeout','semantic_budget','semantic_rounds','semantic_seconds','candidate_limit']}))
            output=self.directory/('output-'+key+'.jsonl')
            command=[sys.executable,'-m','ink_knowledge.recipes','--recipe',recipe['id'],'--stream','--context',str(path),'-o',str(output)]
            if self.options.registry:command+=['--registry',str(self.options.registry)]
            jobs.append(dict(recipe=recipe,key=key,command=command,env=environment,output=output,
                cache=self.directory/('recipe-'+key+'.jsonl'),stdout=self.directory/(key+'.stdout'),stderr=self.directory/(key+'.stderr')))
        from .recipe_streams import run
        stream=run(jobs,getattr(self.options,'recipe_workers',2),self.deadline,self.options.proposal_timeout,
            min(128_000_000,getattr(self.options,'memory_bytes',512_000_000)),dispatch_counts=self.recipe_dispatches)
        # Preserve discovery opportunities on this exact source. Otherwise a
        # fast stream can fill the parent allowance before another recipe has
        # its first result, and child rewrites may erase that recipe's match.
        # Buffer bytes, not parsed proof trees; all released proposals still
        # pass the ordinary complete-chain checker in explore(). Drain families
        # round-robin so an early flood cannot hide later composed prefixes.
        from collections import deque
        waiting={};waiting_families=deque();ready=set();waiting_bytes=0;buffered=0;dropped=0
        first_responses=bool(getattr(self.options,'expansion_limit',32))
        waiting_limit=min(16_000_000,getattr(self.options,'memory_bytes',512_000_000)//8)
        def take_waiting():
            nonlocal waiting_bytes
            name=waiting_families.popleft();queue=waiting[name];raw=queue.popleft()
            if queue:waiting_families.append(name)
            else:del waiting[name]
            waiting_bytes-=len(raw)
            return name,raw
        def proposal(raw,name):
            row=json.loads(raw)
            if row['status']=='plan':row=dict(status='proposal',label=row['label'],steps=row['package']['steps'])
            return dict(row,recipe=name)
        try:
            for job,event in stream:
                while waiting and len(ready)==len(jobs):
                    name,raw=take_waiting()
                    yield proposal(raw,name)
                recipe=job['recipe'];name=recipe['id'];key=job['key']
                if event['kind']=='done':
                    ready.add(name)
                    complete.add(name)
                    if event['cached']:self.recipe_cache_hits+=1
                    if event['complete']and key in headers and key not in invalid:
                        if not event['cached']:shutil.copyfile(job['output'],job['cache'])
                        status='visited';reason=None
                    else:
                        status='partial';reason=event['reason']or'invalid recipe stream'
                    self.notes.append(dict(source=state['source'],recipe=name,status=status,reason=reason,counts=counts.get(key,{}),elapsed_seconds=event['elapsed_seconds']));continue
                if key in invalid:continue
                try:
                    row=json.loads(event['raw'])
                    if key not in headers:
                        if row!={'recipe':name,'registry_sha256':self.registry_digest}:raise ValueError('recipe header/registry changed')
                        headers.add(key);continue
                    status=row['status'];counts.setdefault(key,{})[status]=counts.get(key,{}).get(status,0)+1
                    if status=='declined':ready.add(name);self.notes.append(dict(source=state['source'],recipe=name,**row));continue
                    if status=='diagnostic':
                        # Untrusted search observations for planning diagnostics only.
                        self.notes.append(dict(source=state['source'],recipe=name,status='diagnostic',label=row.get('label'),diagnostics=row.get('diagnostics')));continue
                    if status=='migration':
                        before=self.directory/'migration-from.json';after=self.directory/'migration-to.json';bridge=self.directory/'migration.json';source=self.directory/'migration-core.json'
                        before.write_bytes(canonical(row['source'])+b'\n');after.write_bytes(canonical(row['target'])+b'\n');bridge.write_bytes(canonical(row['bridge'])+b'\n');source.write_bytes(canonical(state['core'])+b'\n')
                        receipt=self.invoke('check-migration',source,before,after,bridge,'--core')
                        ready.add(name)
                        self.notes.append(dict(source=state['source'],recipe=name,status='checked-migration',receipt=receipt));continue
                    if status=='plan':row=dict(status='proposal',label=row['label'],steps=row['package']['steps'])
                    elif status!='proposal':raise ValueError('unhandled recipe result '+status)
                    size=len(event['raw'])
                    if proposal_bytes+size>getattr(self.options,'memory_bytes',512_000_000):
                        self.notes.append(dict(source=state['source'],recipe=name,status='deferred',reason='proposal byte budget'));continue
                    proposal_bytes+=size
                    previously_ready=name in ready;ready.add(name)
                    if first_responses and previously_ready and len(ready)<len(jobs):
                        if waiting_bytes+size<=waiting_limit:
                            if name not in waiting:waiting[name]=deque();waiting_families.append(name)
                            waiting[name].append(event['raw']);waiting_bytes+=size;buffered+=1
                        else:dropped+=1
                        continue
                    yield dict(row,recipe=name)
                except (ValueError,KeyError,TypeError,OSError,subprocess.TimeoutExpired)as error:
                    ready.add(name)
                    invalid.add(key);self.notes.append(dict(source=state['source'],recipe=name,status='declined',reason=str(error)[-2000:]))
            while waiting:
                name,raw=take_waiting()
                yield proposal(raw,name)
        finally:
            stream.close()
            self.notes.append(dict(source=state['source'],recipe='discovery-scheduling',status='diagnostic',
                diagnostics=dict(first_response_reservation=first_responses,ready_families=len(ready),eligible_families=len(jobs),
                    buffered_proposals=buffered,dropped_proposals=dropped,buffer_byte_limit=waiting_limit,
                    buffered_order='round-robin recipe families; FIFO within each family',
                    scope='Bounded proposal ordering only; full-chain admission and global resource limits unchanged')))
            # A state/proof limit closes this generator before code following
            # finally can run. Retain the omitted-family diagnostics on that
            # path too; absence must never look like completed discovery.
            unfinished=False
            for job in jobs:
                if job['recipe']['id']not in complete:
                    unfinished=True
                    self.notes.append(dict(source=state['source'],recipe=job['recipe']['id'],status='deferred',reason='expansion closed before recipe completion'))
        if dropped:yield dict(status='search-limit',reason='proposal-buffer')
        if unfinished:yield dict(status='search-limit',reason='time')
    def structural_priority(self,state):
        # The structural hypothesis orders exploration only. It cannot select a
        # physically different implementation without comparable observations.
        from ink_knowledge.cost_models import structural_prices
        observed=getattr(self.options,'observed_frequencies',{})
        frequencies=observed if any(weight>0 for weight in observed.values()) else self.default_frequencies
        return structural_priority(state['core'],frequencies,structural_prices())

    def priority(self,state):
        default=self.structural_priority(state)
        goal=getattr(self,'search_goal',None)
        if goal is None:return default
        observed=getattr(self.options,'observed_frequencies',{})
        frequencies=observed if any(weight>0 for weight in observed.values())else self.default_frequencies
        return goal.score(state,fingerprint(state),self.options.target,frequencies,default,deadline=self.deadline)

    def priority_epoch(self):
        goal=getattr(self,'search_goal',None)
        return goal.generation if goal else 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler',type=Path,required=True);p.add_argument('--source',type=Path,required=True)
    p.add_argument('--contract-proofs',type=Path);p.add_argument('--core',action='store_true');p.add_argument('--knowledge-root',type=Path,required=True)
    p.add_argument('--termination-proofs',type=Path)
    p.add_argument('--snapshot',type=Path);p.add_argument('--registry',type=Path);p.add_argument('--target',default='rust');p.add_argument('-o',type=Path,required=True)
    p.add_argument('--planning-effort',choices=sorted(EFFORTS),default='balanced')
    p.add_argument('--budget',type=int);p.add_argument('--state-limit',type=int)
    p.add_argument('--expansion-limit',type=int,help='proof attempts per state before exploring children; 0 enumerates each parent exhaustively')
    p.add_argument('--time-seconds',type=int);p.add_argument('--memory-bytes',type=int,default=512_000_000)
    p.add_argument('--check-timeout',type=int,default=120);p.add_argument('--proposal-timeout',type=int)
    p.add_argument('--recipe-workers',type=int,default=2,help='bounded simultaneous recipe processes')
    p.add_argument('--semantic-seconds',type=int,help='semantic search time cap per producer')
    p.add_argument('--semantic-budget',type=int);p.add_argument('--semantic-rounds',type=int,default=None)
    p.add_argument('--candidate-limit',type=int,default=4096);p.add_argument('--emit',type=Path)
    for name in ['profile','workload','target-profile']:p.add_argument('--'+name,type=Path)
    p.add_argument('--measure-workload',type=Path,help='acquire comparable offline observations before selection')
    p.add_argument('--measure-holdout',type=Path,help='independent inputs that may reject, but never choose, the calibrated alternative')
    p.add_argument('--minimum-measured-gain-ppm',type=int,default=100000,help='minimum observed lifecycle gain for freshly calibrated alternatives (default 10%%)')
    p.add_argument('--measure-timeout',type=int,default=120)
    p.add_argument('--reference-budget',type=int,default=100_000_000,help='bounded independent reference-evaluator operations per pure selection call; outside timing')
    p.add_argument('--measure-processes',type=int,default=3,help='fresh offline timing processes, sharing the measurement time budget')
    p.add_argument('--measurement-mode',choices=['auto','off'],default='auto',help='automatically acquire bounded pure typed probes when no workload evidence exists')
    p.add_argument('--cache',choices=['auto','off'],default='auto',help='reuse same-epoch bounded plans with fresh proof replay')
    p.add_argument('--measurement-cache',choices=['auto','off'],help='reuse exact compatible paired timing cohorts after fresh validation; defaults to --cache')
    p.add_argument('--work-workload',type=Path,help='reference-interpreter work of each candidate on these calls (deterministic, no timing)')
    p.add_argument('--work-model',type=Path,help='held-out-validated work model; selects by reference work when no comparable timings exist')
    p.add_argument('--keep-candidates',type=Path,help='write every admitted candidate package to this directory')
    p.add_argument('--search-goal',type=Path,help='ordinary Ink exploration priority fn(search.Candidate, context)->f64')
    p.add_argument('--search-goal-core',action='store_true',help='search goal input is a retained checked-core image')
    p.add_argument('--search-goal-context',type=Path,help='typed goal context captured once for this compilation')
    p.add_argument('--search-goal-context-wire',action='store_true',help='context file uses the exact compiled parameter value-wire schema')
    p.add_argument('--search-goal-entry',default='priority');p.add_argument('--search-goal-revision',type=int,default=0)
    p.add_argument('--search-goal-timeout',type=float,default=1.0);p.add_argument('--search-goal-memory-mb',type=int,default=128)
    p.add_argument('--search-goal-input-bytes',type=int,default=4_000_000);p.add_argument('--search-goal-node',default='node')
    p.add_argument('--migration-count',type=int,default=0);p.add_argument('--memory-limit',type=int)
    args=effort_options(p.parse_args())
    if args.measurement_cache is None:args.measurement_cache=args.cache
    if bool(args.search_goal)!=bool(args.search_goal_context):p.error('search goal needs both source and context')
    if (args.search_goal_core or args.search_goal_context_wire)and not args.search_goal:p.error('search goal format flags need --search-goal')
    if not 0<=args.search_goal_revision<=9_007_199_254_740_991:p.error('bounded search goal revision required')
    if not 0<args.search_goal_timeout<=30 or not 16<=args.search_goal_memory_mb<=512 or not 1<=args.search_goal_input_bytes<=4_000_000:p.error('bounded search goal process budgets required')
    if not 1<=args.recipe_workers<=8:p.error('recipe workers must be between 1 and 8')
    if not 0<=args.semantic_seconds<=86400:p.error('semantic seconds must be between 0 and 86400')
    if any(getattr(args,n)<0 for n in ['expansion_limit','budget','state_limit','time_seconds','memory_bytes','check_timeout','proposal_timeout','semantic_budget','candidate_limit']):p.error('planning budgets must be nonnegative')
    if args.state_limit<1 or args.memory_bytes<1 or args.check_timeout<1 or args.proposal_timeout<1:p.error('positive state/memory/process budgets required')
    if args.semantic_rounds is not None and args.semantic_rounds<0:p.error('semantic rounds must be nonnegative')
    if not 1<=args.measure_timeout<=600:p.error('measurement process budget must be between 1 and 600 seconds')
    if not 1<=args.reference_budget<=10_000_000_000:p.error('reference budget must be between 1 and 10000000000 operations')
    if not 1<=args.measure_processes<=8:p.error('measurement processes must be between 1 and 8')
    if not 0<=args.minimum_measured_gain_ppm<1_000_000:p.error('minimum measured gain must be between 0 and 999999 ppm')
    if args.measure_holdout and not args.measure_workload:p.error('holdout requires a measurement workload')
    if args.measure_holdout and args.target not in {'javascript','rust'}:p.error('typed holdout requires the JavaScript or native Rust measurement adapter')
    if args.measure_holdout:
        from .offline_measurements import independent_workloads
        independent_workloads(args.measure_workload,args.measure_holdout)
    if args.work_model and not args.work_workload:p.error('--work-model needs --work-workload')
    work_model=None
    if args.work_model:
        from .work_model import load as load_work_model
        work_model=load_work_model(args.work_model)
    root=args.knowledge_root.resolve();compiler=args.compiler.resolve();store=Store(root,args.snapshot)
    store.ensure_index()
    registry,digest=load(args.registry,store)
    with tempfile.TemporaryDirectory(prefix='ink-compiled-planning-')as temporary:
        directory=Path(temporary);original=directory/'original.json'
        if args.core:original.write_bytes(args.source.read_bytes())
        else:
            result=subprocess.run([str(compiler),'emit-core',str(args.source),'-o',str(original),*(['--contract-proofs',str(args.contract_proofs)] if args.contract_proofs else []),*(['--termination-proofs',str(args.termination_proofs)] if args.termination_proofs else [])],capture_output=True,text=True,timeout=args.check_timeout)
            if result.returncode:raise ValueError(result.stderr)
        source=json.loads(subprocess.check_output([str(compiler),'check-core',str(original)],text=True,timeout=args.check_timeout))['core_sha256']
        from ink_knowledge.usage_profiles import discover
        usage_profiles=discover(store,source,args.target)
        args.observed_frequencies={}
        for profile in usage_profiles:
            for phase,count in profile['counts'].items():args.observed_frequencies[phase]=args.observed_frequencies.get(phase,0)+count
        if args.measure_workload:
            from .offline_measurements import read_workload
            training,_=read_workload(args.measure_workload)
            for phase,count in workload_frequencies(training).items():
                args.observed_frequencies[phase]=args.observed_frequencies.get(phase,0)+count
        args.observed_resources=dict(peak_pending=max((p['peak_pending'] for p in usage_profiles),default=0),peak_pending_bytes=max((p['peak_pending_bytes'] for p in usage_profiles),default=0)) if usage_profiles else None
        initial=dict(schema=1,semantics=SEMANTICS,input_core_sha256=source,steps=[])
        planner=Planner(compiler,original,root,directory,registry['recipes'],digest,args)
        from . import compiled_cache
        cache_execution=compiled_cache.execution_binding(planner,args)
        cache_key=compiled_cache.key(planner,source,store.snapshot_id,args,usage_profiles,execution=cache_execution)
        cached=compiled_cache.load(root,cache_key)if args.cache=='auto'and not args.measure_workload else None
        if cached is not None:
            try:
                packet=cached['package']
                if packet['input_core_sha256']!=source:raise ValueError('cached source differs')
                replay=directory/'cached-plan.json';replay.write_bytes(canonical(packet)+b'\n')
                planner.invoke('check-plan',original,replay,'--core','--target',args.target)
                if code_fingerprint()!=planner.code_hash or hashlib.sha256(compiler.read_bytes()).hexdigest()!=planner.compiler_hash:raise ValueError('execution machinery changed during cached replay')
                if compiled_cache.execution_binding(planner,args)!=cache_execution:raise ValueError('execution context changed during cached replay')
                if args.emit:planner.invoke('emit-plan',original,replay,'--core','--target',args.target,'-o',args.emit)
                args.o.parent.mkdir(parents=True,exist_ok=True);args.o.write_bytes(canonical(packet)+b'\n')
                receipt=dict(cached['receipt'],cache=dict(hit=True,key=cache_key,origin_created_unix=cached['created_unix'],scope='Historical search/cost diagnostics reused; only selected full chain freshly replayed'))
                if planner.search_goal:
                    receipt['search_goal']={**planner.search_goal.export(args.o),'historical':receipt.get('search_goal')}
                from .planning_diagnostics import diagnose
                receipt['diagnostics']=diagnose(receipt)
                Path(str(args.o)+'.receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
                print(json.dumps(dict(status='checked',cache=receipt['cache'],source=source,selected=identity(packet))))
                planner.close();return
            except (ValueError,KeyError,TypeError,OSError,subprocess.TimeoutExpired)as error:
                planner.notes.append(dict(recipe='compiled-cache',status='declined',reason=str(error)[-2000:]))
        states,receipt=explore(initial,planner.expand,planner.check,
            planner.priority if planner.search_goal else planner.structural_priority,
            args.budget,args.state_limit,args.time_seconds,args.memory_bytes,args.expansion_limit,
            planner.priority_epoch if planner.search_goal else None)
        if hashlib.sha256(compiler.read_bytes()).hexdigest()!=planner.compiler_hash or code_fingerprint()!=planner.code_hash:raise ValueError('compiler or planning knowledge changed during search')
        from ink_knowledge.implementation_candidates import publish_candidates
        packages=[package for package,_ in states.values()]
        if any(getattr(args,n)is not None for n in ['profile','workload','target_profile'])and not all(getattr(args,n)is not None for n in ['profile','workload','target_profile']):p.error('selection needs profile, workload and target-profile together')
        store,candidates=publish_candidates(root,packages)
        measurements=[measurement_id(c,planner.compiler_hash,args.target)for c in candidates]
        baseline=initial;selected=baseline;selection=dict(reason='missing comparable lifecycle evidence; baseline retained')
        if usage_profiles and not args.measure_workload and not any(getattr(args,n)is not None for n in ['profile','workload','target_profile']):
            from .usage_selection import select
            eligible=[m for m,(_,s)in zip(measurements,states.values())if s.get('capability',{}).get('emittable',True)]
            chosen,selection=select(store,source,eligible,usage_profiles,measurements[0],args.memory_limit)
            selected=packages[measurements.index(chosen)]
        acquisition=None
        automatic_probe=None
        if args.measurement_mode=='auto'and not args.measure_workload and not usage_profiles and not any(getattr(args,n)is not None for n in ['profile','workload','target_profile']):
            from ink_knowledge.selection_probes import create
            try:spec,automatic_probe=create(json.loads(original.read_bytes()),target=args.target)
            except (ValueError,TypeError,KeyError)as error:spec=None;automatic_probe=dict(reason='typed probes declined: '+str(error))
            if args.target not in {'javascript','rust'}:
                spec=None;automatic_probe['reason']='no installed offline measurement adapter for '+args.target
            if args.memory_limit is not None or args.migration_count:
                spec=None;automatic_probe['reason']='synthetic pure timing probes do not establish memory or migration lifecycle costs'
            if spec is not None:
                args.measure_workload=directory/'automatic-probes.json';args.measure_workload.write_text(json.dumps(spec,allow_nan=False))
        if args.measure_workload:
            if any(getattr(args,n)is not None for n in ['profile','workload','target_profile']) or args.migration_count:raise ValueError('offline pure-call acquisition cannot combine existing profiles or migration')
            from .offline_measurements import acquire,validated
            from ink_knowledge.selection_probes import policy
            from .measured_selection import shortlist,proposal_families
            controls=policy() if automatic_probe is not None else None;checked_states=[s for _,s in states.values()]
            families=proposal_families([fingerprint(s) for s in checked_states],receipt['edges'])
            entries=[phase[5:] for phase in planner.default_frequencies if phase.startswith('call:')]
            indices=shortlist(checked_states,planner.structural_priority,controls['candidates'],families,entries) if controls else list(range(len(packages)))
            try:
                target,workload,profile,acquisition=acquire(planner,store,[packages[i]for i in indices],[checked_states[i]for i in indices],[measurements[i]for i in indices],args.measure_workload,controls,automatic_inputs=automatic_probe is not None)
                acquisition['shortlist']=dict(measured_indices=indices,admitted=len(packages),limit=controls['candidates'] if controls else len(packages),
                    measured_families=sorted(set().union(*(families[i] for i in indices))),
                    admitted_families=sorted(set().union(*families)),
                    allocation='first admitted recipe ancestry and changed original entry before repeated variants' if controls else 'all admitted candidates',
                    unmeasured_reason='bounded automatic measurement candidate budget')
            except (ValueError,OSError,subprocess.TimeoutExpired)as error:
                if automatic_probe is None:raise
                automatic_probe['reason']='offline probes declined: '+str(error)[-2000:]
                if hasattr(error,'input_validation'):automatic_probe['input_validation']=error.input_validation
        elif all(getattr(args,n)is not None for n in ['profile','workload','target_profile']):
            profile=json.loads(args.profile.read_bytes());workload=json.loads(args.workload.read_bytes());target=json.loads(args.target_profile.read_bytes())
        if acquisition is not None or all(getattr(args,n)is not None for n in ['profile','workload','target_profile']):
            if target.get('backend')!=args.target:raise ValueError('measurement backend must match emission lane')
            eligible=[m for m,(_,s)in zip(measurements,states.values())if s.get('capability',{}).get('emittable',True)]
            if acquisition is not None:eligible=validated(eligible,acquisition)
            guard=dict(minimum_gain_ppm=args.minimum_measured_gain_ppm,sample_guard=True)if acquisition is not None and automatic_probe is None else {}
            chosen,selection=rank(store,source,eligible,target,workload,profile,measurements[0],args.migration_count,args.memory_limit,
                {m:'migrate:'+measurements[0]+':portable:'+m for m in measurements[1:]},**guard)
            if acquisition is not None and acquisition.get('schema')==2:
                from .state_selection import choose as choose_state
                chosen,paired=choose_state(acquisition['acquisition'],profile,measurements[0],list(selection['total_ns']),args.minimum_measured_gain_ppm)
                selection['uncertainty_guard']=paired;selection['reason']=paired['reason'];selection['selected_measurement']=chosen
            if acquisition is not None and automatic_probe is not None:
                from .measured_selection import choose
                setup={}
                for row in acquisition['acquisition'].get('module_load',[]):
                    setup.setdefault(row['measurement'],{})[row.get('process',0)]=int(row.get('setup_ns',float(row.get('module_load_ms','0'))*1000000))
                chosen,guard=choose(acquisition['acquisition'],profile,measurements[0],controls,setup)
                if chosen not in selection['total_ns']:chosen=measurements[0]
                selection['uncertainty_guard']=guard
                selection['reason']=guard['reason']
                selection['selected_measurement']=chosen
            if acquisition is not None:
                if args.measure_holdout:
                    selected_indices=[0] if chosen==measurements[0] else [0,measurements.index(chosen)]
                    held_target,held_workload,held_profile,held_acquisition=acquire(planner,store,[packages[i]for i in selected_indices],[list(states.values())[i][1]for i in selected_indices],[measurements[i]for i in selected_indices],args.measure_holdout,
                        disjoint_inputs=acquisition['acquisition']['input_fingerprints'])
                    if set(acquisition['acquisition']['input_fingerprints'])&set(held_acquisition['acquisition']['input_fingerprints']):raise ValueError('holdout normalized typed inputs overlap selection inputs')
                    if held_workload==workload:raise ValueError('holdout must have independent input provenance')
                    if held_profile!=profile:raise ValueError('holdout must retain the lifecycle objective weights')
                    held_choice,held_selection=rank(store,source,validated([measurements[i]for i in selected_indices],held_acquisition),held_target,held_workload,held_profile,measurements[0],
                        minimum_gain_ppm=args.minimum_measured_gain_ppm,sample_guard=True)
                    if held_acquisition.get('schema')==2:
                        from .state_selection import choose as choose_state
                        held_choice,paired=choose_state(held_acquisition['acquisition'],held_profile,measurements[0],list(held_selection['total_ns']),args.minimum_measured_gain_ppm)
                        held_selection['uncertainty_guard']=paired;held_selection['reason']=paired['reason']
                    proposed=chosen
                    if held_choice!=chosen:chosen=measurements[0]
                    selection['holdout']=dict(proposed=proposed,accepted=chosen==proposed,selection=held_selection,acquisition=held_acquisition,
                        scope='Independent rejection gate; holdout does not rank new alternatives')
            selected=packages[measurements.index(chosen)]
        work=None
        if args.work_workload:
            from .work_model import acquire as acquire_work
            work=acquire_work(planner,packages,[s for _,s in states.values()],measurements,args.work_workload)
        # Timings, when present, always decide. The work model only replaces
        # the evidence-free default, and only with a validated calibration.
        if work_model is not None and selected is baseline and selection.get('reason','').startswith('missing comparable'):
            from .work_model import select as select_by_work
            eligible=[m for m,(_,s)in zip(measurements,states.values())if s.get('capability',{}).get('emittable',True)]
            chosen,selection=select_by_work(work_model[0],work_model[1],work,measurements,eligible,measurements[0],
                memory_limit=args.memory_limit,migration_count=args.migration_count)
            selected=packages[measurements.index(chosen)]
        # Maintained folds use the same lifecycle evidence/work-model gate as
        # every other candidate. Asymptotic complexity alone cannot pay for
        # construction, maintenance, memory or migration on this workload.
        if args.keep_candidates:
            args.keep_candidates.mkdir(parents=True,exist_ok=True)
            for m,package in zip(measurements,packages):(args.keep_candidates/(m+'.plan.json')).write_bytes(canonical(package)+b'\n')
        # A selected packet must also pass fresh whole-chain replay before emission.
        checked=planner.check(selected)
        replay=directory/'frozen-replay.json';replay.write_bytes(canonical(selected)+b'\n')
        planner.invoke('check-plan',original,replay,'--core','--target',args.target)
        if hashlib.sha256(compiler.read_bytes()).hexdigest()!=planner.compiler_hash or code_fingerprint()!=planner.code_hash:raise ValueError('compiler or planning knowledge changed during planning')
        if load(args.registry,Store(root,root/'store/snapshots'/f'{planner.snapshot}.json'))[1]!=digest:raise ValueError('recipe registry changed during planning')
        if compiled_cache.execution_binding(planner,args)!=cache_execution:raise ValueError('execution context changed during planning')
        args.o.parent.mkdir(parents=True,exist_ok=True);args.o.write_bytes(canonical(selected)+b'\n')
        receipt.update(dict(schema=1,semantics=SEMANTICS,status='checked',source=source,compiler_sha256=planner.compiler_hash,
            registry_sha256=digest,producer_sha256=planner.code_hash,planning_budgets=dict(effort=args.planning_effort,recipe_workers=args.recipe_workers,**{name:getattr(args,name)for name in EFFORTS['balanced']}),reused_proof_steps=planner.reused_steps,recipe_cache_hits=planner.recipe_cache_hits,source_snapshot=planner.snapshot,publication_snapshot=store.snapshot_id,coverage=indexed_coverage(Store(root,root/'store/snapshots'/f'{planner.snapshot}.json')),recipes=planner.notes,
            selection=selection,automatic_probe=automatic_probe,measurement_acquisition=acquisition,work_acquisition=work,selected=identity(selected),candidates=[dict(candidate=c,measurement=m,plan=identity(pkg),state=fingerprint(state),capability=state.get('capability'))for c,m,(pkg,state)in zip(candidates,measurements,states.values())]))
        receipt['recipe_scheduling']=dict(dispatches=planner.recipe_dispatches,
            scope='Actual worker/cache dispatch opportunities across expansions; least-served families within database priorities. No proof or profitability authority.')
        if planner.search_goal:receipt['search_goal']=planner.search_goal.export(args.o)
        from .planning_diagnostics import diagnose
        receipt['diagnostics']=diagnose(receipt)
        Path(str(args.o)+'.receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
        planner.close()
        if args.emit:
            command=[str(compiler),'emit-plan',str(original),str(args.o.resolve()),'--core','--target',args.target,'-o',str(args.emit)]
            result=subprocess.run(command,capture_output=True,text=True,timeout=args.check_timeout)
            if result.returncode:raise ValueError(result.stderr)
        if args.cache=='auto':
            first_cache=compiled_cache.save(root,cache_key,selected,receipt)
            # Ordinary publication appends source-bound candidates. The exact
            # output snapshot is a second valid key, never an arbitrary latest.
            args.measure_workload=None if automatic_probe is not None else args.measure_workload
            next_key=compiled_cache.key(planner,source,Store(root).snapshot_id,args,usage_profiles,execution=cache_execution)
            next_cache=compiled_cache.save(root,next_key,selected,receipt)
            if first_cache is False or next_cache is False:
                print('warning: optional compiled-plan cache maintenance unavailable; checked output retained',file=sys.stderr)
        print(json.dumps({k:v for k,v in receipt.items()if k not in {'edges','rejected','recipes','candidates','coverage','diagnostics'}}))

if __name__=='__main__':main()
