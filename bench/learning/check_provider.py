"""Check actual model access and replay its answer before registering a study.

This smoke control establishes protocol availability, never benchmark efficacy.
"""
import argparse
import json
from pathlib import Path
import subprocess
import time


def check(compiler, model, output):
    from ink_knowledge import Store, identity, semantic_entry
    from ink_knowledge.proposal_views import ProposalViews
    from ink_planner.learning_protocol import file_hash, write
    from ink_planner.learning_provider import CodexProvider
    from producers.contract_proofs import proof_semantics
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    compiler = str(Path(compiler).resolve())
    source, core = output/'control.ink', output/'core.json'
    source.write_text('module control;fn run(x:u32)->u32{return x+0;}')
    subprocess.run([compiler, 'emit-core', str(source), '-o', str(core)], check=True, capture_output=True)
    scalar = {'Value': 'U32'}
    x = dict(sort=scalar, node={'Free': 'x'})
    zero = dict(sort=scalar, node={'Word': 0})
    term = dict(sort=scalar, node={'Op': ['binary:+', [x, zero]]})
    provider = CodexProvider(output, time.monotonic()+25, model=model)
    task = dict(params={'x': scalar}, conditions=[], goal={'from': term, 'to': x}, definition_context={},
                instruction='Return exactly the supplied equation with proof Normalize and dependencies [].')
    task['format'] = dict(params={'x': scalar}, conditions=[], **{'from': term, 'to': x}, proof='Normalize', dependencies=[])
    write(output/'request.json', task)
    try:
        candidate = provider.propose(task)
    except (ValueError, json.JSONDecodeError) as error:
        candidate = provider.propose(dict(task, checker_error=str(error), instruction='Repair the malformed response; return exactly the supplied format as valid JSON.'))
    declaration = dict(candidate, schema=1, semantics=proof_semantics(candidate['proof']))
    obj = semantic_entry(declaration)
    ident = identity(obj)
    store = Store.publish(output/'knowledge', [])
    packet = ProposalViews(store, {ident: obj}, output/'view').bundle([ident])
    path = output/'packet.json'
    write(path, packet)
    subprocess.run([compiler, 'knowledge-check', str(core), str(path)], check=True, capture_output=True)
    receipt = dict(status='checked', model=model, compiler_sha256=file_hash(compiler),
                   inference=provider.receipts, candidate=ident,
                   scope='Availability and real proof replay only; never held-out effectiveness evidence')
    write(output/'result.json', receipt)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True)
    parser.add_argument('--model', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.compiler, args.model, args.output)))
