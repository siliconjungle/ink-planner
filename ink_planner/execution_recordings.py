"""Import explicit runtime region recordings into the existing offline selector.

These are observations, never semantic witnesses. The acquisition must bind
scope to the actual checked execution/artifacts and validate complete results.
"""
from ink_knowledge import Store,canonical
from .execution_lifecycle import expand,KIND
from .representation_selection import phase_workload


def import_recordings(records,program,plans,target,workload,baseline,*,buffer_limits=None):
    if not isinstance(records,list) or not 1<=len(records)<=1024 or len(canonical(records))>16_000_000:
        raise ValueError('execution recording aggregate budget')
    if not isinstance(plans,list) or not 1<=len(plans)<=32 or len(set(plans))!=len(plans) or baseline not in plans:
        raise ValueError('execution recording plans')
    variants={};preparation=None;captured=[]
    for item in records:
        if not isinstance(item,dict) or set(item)!={'recording','peak_bytes','description'}:
            raise ValueError('execution recording envelope')
        record=item['recording']
        if not isinstance(record,dict) or set(record)!={'schema','kind','scope','preparation','variant','samples','elapsed_ns','disclosure'} or type(record['schema'])is not int or record['schema']!=1 or record['kind']!='ink-execution-recording-v1':
            raise ValueError('execution recording schema')
        plan=record['scope']
        if plan not in plans:raise ValueError('execution recording foreign scope')
        if preparation is None:preparation=record['preparation']
        if preparation!=record['preparation']:raise ValueError('execution recording preparation changed')
        variant=record['variant']
        if plan in variants and canonical(variants[plan])!=canonical(variant):
            raise ValueError('execution recording lifetime changed')
        variants[plan]=variant
        samples=record['samples']
        if not isinstance(samples,list) or not 1<=len(samples)<=512:
            raise ValueError('execution recording sample budget')
        phases={}
        for sample in samples:
            if not isinstance(sample,dict) or set(sample)!={'phase','ns'} or not isinstance(sample['phase'],str) or sample['phase']in phases or not isinstance(sample['ns'],str) or not sample['ns'].isascii() or not sample['ns'].isdigit() or len(sample['ns'])>40:
                raise ValueError('execution recording phase sample')
            phases[sample['phase']]=sample['ns']
        elapsed=record['elapsed_ns']
        if not isinstance(elapsed,str) or not elapsed.isascii() or not elapsed.isdigit() or len(elapsed)>40 or int(elapsed)!=sum(map(int,phases.values())):
            raise ValueError('execution recording incomplete elapsed boundary')
        captured.append((plan,phases,item['peak_bytes']))
    if set(variants)!=set(plans):raise ValueError('execution recording missing plan')
    profile=dict(schema=2,kind=KIND,preparation=preparation,variants=variants,buffer_limits=buffer_limits or {})
    frequencies,receipt=expand(profile,plans,baseline)
    observations=[]
    for plan,phases,peak in captured:
        variant=variants[plan];steps={step['phase']:step for step in variant['steps']if step['count']}
        # A recorder measures each complete region once; silently expanding a
        # repeated region would invent an unmeasured price/acquisition boundary.
        if set(steps)!=set(phases) or any(step['count']!=1 for step in steps.values()):
            raise ValueError('execution recording phase coverage/count')
        binding=receipt['variants'][plan]['binding']
        for phase,ns in phases.items():
            name=binding+':'+phase
            if name not in frequencies[plan]:raise ValueError('execution recording unbound phase')
            observation=dict(schema=1,program=program,entries=[],plan=plan,target=target,
                workload=phase_workload(workload,name),metrics=dict(complete_call_ns=[ns],peak_bytes=peak))
            Store.validate_observation(observation);observations.append(observation)
    return profile,observations,receipt
