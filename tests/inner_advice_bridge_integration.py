#!/usr/bin/env python3
"""Real checker controls for inner advice and cross-module bridge reuse.

Run with both development packages on PYTHONPATH and --compiler PATH.
All fixtures and stores are small and owned by the supplied output directory.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess

from ink_knowledge import Store, identity, semantic_entry
from ink_knowledge.proposal_views import ProposalViews
from ink_planner.inner_advice import InnerAdvice
from ink_planner.semantic_search import search, SelectionChecker, selection_roots
from producers.semantic_laws import examples, law
from producers.bridge_lemmas import checked_discovery
from producers.beta_specialization15 import free_parameters


def invoke(compiler, *args, accept=True):
    result = subprocess.run([str(compiler), *map(str, args)], capture_output=True, text=True, timeout=60)
    if accept and result.returncode:
        raise AssertionError(result.stderr)
    return result


def export(compiler, directory, name, body):
    source = directory / (name + '.ink')
    source.write_text('module ' + name + ';\n' + body + '\n')
    core = directory / (name + '.core.json')
    subject = directory / (name + '.subject.json')
    invoke(compiler, 'emit-core', source, '-o', core)
    invoke(compiler, 'emit-semantic', source, '-o', subject)
    return source, core, json.loads(subject.read_text())


def planned(compiler, core, subject, store, directory, roots, advice=None, budget=16):
    directory.mkdir(parents=True, exist_ok=True)
    objects = {i: dict(obj['payload'], dependencies=obj['dependencies'])
               for i, obj in store.bundle(list(store.members()))['objects'].items() if obj['kind'] == 'rewrite'}
    checker = SelectionChecker(compiler, core, store, directory)
    try:
        assert checker.check([])
        applications, receipt = search(subject, dict(roots=roots, objects=objects), checker.check,
            inner_advice=advice, budget=budget, width=2, rounds=8)
        packet = dict(schema=1, semantics='ink-evidence-v1', input_core_sha256=subject['input_core_sha256'],
            knowledge=store.bundle(selection_roots(applications)), applications=applications)
        path = directory / 'selection.json'
        path.write_text(json.dumps(packet, separators=(',', ':')) + '\n')
        invoke(compiler, 'check-selection', core, path)
        return applications, receipt, path
    finally:
        checker.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    directory = args.output.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    compiler = args.compiler.resolve()
    base = next(l for l in examples() if l['params'] == {'xs': {'Value': {'List': 'U32'}}})
    good = semantic_entry(base)
    good_id = identity(good)
    # Valid theorems with stronger, unestablished conditions are realistic
    # near misses. These are designed controls, not held-out performance data.
    false = dict(sort={'Value': 'Bool'}, node={'Bool': False})
    true = dict(sort={'Value': 'Bool'}, node={'Bool': True})
    impossible = {'from': false, 'to': true}
    bad = []
    for count in range(1, 65):
        obj = semantic_entry(dict(base, conditions=[impossible] * count))
        if identity(obj) < good_id:
            bad.append(obj)
        if len(bad) >= 6:
            break
    assert len(bad) >= 4
    obligation = {'from': base['from'], 'to': base['to']}
    root = semantic_entry(law(base['params'], base['from'], base['to'],
        {'Hypothesis': 0}, conditions=[obligation]))
    root_id = identity(root)
    store = Store.publish(directory / 'advice-knowledge', [good, root, *bad])
    source, core, subject = export(compiler, directory, 'advice_control',
        'fn target(xs:List<u32>)->List<u32>{return xs.map(fn(x)=>x);}')
    view = directory / 'all-supports.json'
    view.write_text(json.dumps(store.bundle(list(store.members()))))
    invoke(compiler, 'knowledge-check', core, view)
    ordinary, old, _ = planned(compiler, core, subject, store, directory/'ordinary', [root_id], budget=4)
    advised, new, selection = planned(compiler, core, subject, store, directory/'advised', [root_id],
                                      advice=InnerAdvice(), budget=4)
    assert not ordinary and advised and new['attempts'] <= old['attempts']
    values = directory/'values.json'
    values.write_text('[[0,1,4294967295]]\n')
    expected = invoke(compiler, 'run', source, 'target', values).stdout
    actual = invoke(compiler, 'run', source, 'target', values, '--selection', selection).stdout
    assert json.loads(expected) == json.loads(actual)

    generic = Store.publish(directory/'base', [semantic_entry(l) for l in examples()])
    generic.rebuild()
    _, discovery_core, discovery_subject = export(compiler, directory, 'discovery',
        'fn original(xs:List<u32>)->List<u32>{return xs.map(fn(x)=>x).map(fn(x)=>x);}')
    body = discovery_subject['functions']['original']
    observe = lambda term: dict(sort={'Value': 'U64'}, node={'Op': ['call:count', [term]]})
    goal = dict(params=free_parameters(body), conditions=[],
                goal={'from': observe(body), 'to': observe(dict(sort=body['sort'], node={'Free': 'xs'}))})
    discovered, receipt = checked_discovery(compiler, discovery_core, goal, generic,
        directory/'discovered', widths=['U32', 'U64'])
    assert len(receipt['roots']) == 2
    assert receipt['original_obligation_retry'] == 'checked'
    assert all(row['intermediate'] for row in receipt['attempts'] if row['status'] == 'checked')
    consumer, consumer_core, consumer_subject = export(compiler, directory, 'consumer',
        'fn copied(values:List<u32>)->List<u32>{return values.map(fn(x)=>x).map(fn(x)=>x).map(fn(x)=>x);}\n'
        'fn wide(items:List<u64>)->List<u64>{return items.map(fn(x)=>x).map(fn(x)=>x);}')
    invoke(compiler, 'knowledge-check', consumer_core, directory/'discovered/view.json')
    roots = list(discovered.members())
    used, reused, selection = planned(compiler, consumer_core, consumer_subject, discovered,
                                      directory/'reuse', roots)
    baseline_used, baseline_receipt, _ = planned(compiler, consumer_core, consumer_subject, generic,
        directory/'reuse-baseline', list(generic.members()), budget=64)
    assert reused['selected_cost'] == baseline_receipt['selected_cost']
    selected = {step['law'] for step in used} & set(receipt['roots'])
    assert len(selected) == 2, 'both independently checked widths must be selected in a different module'
    expected = invoke(compiler, 'run', consumer, 'copied', values).stdout
    actual = invoke(compiler, 'run', consumer, 'copied', values, '--selection', selection).stdout
    assert json.loads(expected) == json.loads(actual)

    # A canonical, rehashed but false lemma must still fail fresh admission.
    original = discovered.object(receipt['roots'][0])
    forged = copy.deepcopy(dict(schema=1, semantics=original['semantics'],
                                dependencies=original['dependencies'], **original['payload']))
    forged['to'] = dict(sort=forged['to']['sort'], node='Nil')
    bad_object = semantic_entry(forged)
    bad_id = identity(bad_object)
    forged_view = ProposalViews(discovered, {bad_id: bad_object}, directory/'forged')
    path = directory/'forged.json'
    path.write_text(json.dumps(forged_view.bundle([bad_id])))
    assert invoke(compiler, 'knowledge-check', consumer_core, path, accept=False).returncode != 0
    report = dict(schema=1, compiler_sha256=hashlib.sha256(compiler.read_bytes()).hexdigest(),
        advice=dict(ordinary_attempts=old['attempts'], advised_attempts=new['attempts'],
                    ordinary_steps=len(ordinary), advised_steps=len(advised)),
        bridges=dict(discovered=receipt['roots'], reused=sorted(selected),
                     baseline_steps=len(baseline_used), reused_steps=len(used),
                     different_module=True, independently_checked_widths=['U32', 'U64'],
                     canonical_forgery_rejected=True),
        scope='Designed functional controls with real checker replay; not held-out performance evidence')
    (directory/'integration.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
