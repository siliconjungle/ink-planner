"""Scripted invalid/valid model replies; real compiler admission and final replay.

This is a protocol control, explicitly not an LLM effectiveness measurement.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace


def main():
    from ink_knowledge import Store
    from producers.semantic_laws import value, var, word, binary, law
    from ink_planner import compiled_planning, learning_provider
    from ink_planner.learning_policies import install
    compiler=Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory()as directory:
        root=Path(directory);store=Store.publish(root/'knowledge',[])
        source=root/'source.ink';source.write_text('module repair;fn run(x:u32)->u32{return x+0;}')
        core=root/'core.json'
        def invoke(*args):
            r=subprocess.run([str(compiler),*map(str,args)],capture_output=True,text=True,timeout=30)
            if r.returncode:raise ValueError(r.stderr)
            return json.loads(r.stdout)if r.stdout.lstrip().startswith(('{','['))else r.stdout
        invoke('emit-core',source,'-o',core)
        identity=invoke('check-core',core)['core_sha256']
        scalar=value('U32');x=var(scalar,'x')
        good=law({'x':scalar},binary('+',x,word('U32',0)),x)
        bad=dict(good,to=binary('+',x,word('U32',1)))
        class Replies:
            calls=0
            def __init__(self,*args,**kwargs):self.receipts=[]
            def propose(self,context):
                Replies.calls+=1
                if Replies.calls==2:
                    assert context.get('checker_error')
                    assert context['previous_candidate']==bad
                return bad if Replies.calls==1 else good
        class Planner:
            def check(self,package):raise AssertionError('control replays the full package separately')
            def structural_priority(self,state):return 1
            def expand(self,state,states):yield from ()
        compiled_planning.Planner=Planner;learning_provider.CodexProvider=Replies
        request=dict(mode='llm',budgets=dict(llm_seconds=20,llm_tokens=64000),llm_model='scripted-control')
        install(request,root)
        planner=Planner();planner.root=store.root;planner.deadline=time.monotonic()+25;planner.invoke=invoke
        planner.options=SimpleNamespace(target='javascript',check_timeout=20)
        state=dict(source=identity,core=json.loads(core.read_text()))
        rows=list(planner.expand(state,{}));assert Replies.calls==2 and len(rows)==1
        package=dict(schema=1,semantics='ink-compiled-plan-v1',input_core_sha256=identity,steps=rows[0]['steps'])
        path=root/'plan.json';path.write_text(json.dumps(package));invoke('check-plan',core,path,'--core','--target','javascript')
        attempts=json.loads((root/'llm/attempts.json').read_text())
        assert attempts[0]['status']=='rejected'and attempts[1]['status']=='checked'
        print(json.dumps(dict(status='checked',scripted_model_replies=2,false_proof_rejected=True,
            repaired_proof_checked=True,full_plan_freshly_checked=True,
            scope='Scripted protocol control with real compiler; not LLM benchmark evidence')))


if __name__=='__main__':main()
