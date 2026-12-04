import copy
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

from ink_planner.learning_protocol import Ledger, MODES, evaluate, file_hash, fingerprint, fit_ranker, manifest, source_hash, verify_project, write
from ink_planner.learning_trial import copy_index


class Protocol(unittest.TestCase):
    def fixture(self):
        return dict(schema=1,semantics='ink-learning-benchmark-v1',projects=[dict(
            id=split,origin_project='project-'+split,scope='designed-control',split=split,
            families=[split+'-family'],entry=split+'/main.ink',files={split+'/main.ink':fingerprint(split)},
            workload=split+'/workload.json',workload_sha256=fingerprint([split]))
            for split in ('train','development','validation','final')])

    def test_project_family_source_and_workload_leakage_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'manifest.json'
            value=self.fixture();write(path,value);self.assertEqual(manifest(path),value)
            for field in ('origin_project','families','files','workload_sha256'):
                bad=copy.deepcopy(value);bad['projects'][2][field]=bad['projects'][0][field]
                if field=='files':bad['projects'][2]['entry']=bad['projects'][0]['entry']
                write(path,bad)
                with self.subTest(field=field),self.assertRaisesRegex(ValueError,'leakage'):manifest(path)

    def test_manifest_loading_does_not_read_reserved_final_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'manifest.json';write(path,self.fixture())
            self.assertEqual(len(manifest(path)['projects']),4)
            self.assertFalse((Path(directory)/'final').exists())

    def test_project_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            value=self.fixture();value['projects'][0]['id']='../outside'
            path=Path(directory)/'manifest.json';write(path,value)
            with self.assertRaises(ValueError):manifest(path)

    def test_project_modules_and_evaluation_workload_are_exact(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'main.ink').write_text('module a;fn run()->u32{return 1;}')
            write(root/'calls.json',{'phases':{}})
            project=dict(entry='main.ink',files={'main.ink':file_hash(root/'main.ink')},
                         workload='calls.json',workload_sha256=file_hash(root/'calls.json'))
            verify_project(project,root)
            (root/'main.ink').write_text('module a;import "hidden.ink" as hidden;')
            project['files']['main.ink']=file_hash(root/'main.ink')
            with self.assertRaisesRegex(ValueError,'undeclared'):verify_project(project,root)

    def test_git_blob_digest_can_reserve_final_data_without_materialising_it(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'source';path.write_bytes(b'abc')
            digest='git-blob:'+hashlib.sha1(b'blob 3\0abc').hexdigest()
            self.assertEqual(source_hash(path,digest),digest)

    def test_evaluation_claim_is_atomic_and_failed_runs_remain_consumed(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger=Ledger(Path(directory)/'ledger.sqlite')
            def claim(_):
                try:ledger.claim('dataset','validation','frozen',['source:abc']);return True
                except ValueError:return False
            with ThreadPoolExecutor(max_workers=2) as pool:self.assertEqual(sum(pool.map(claim,range(2))),1)
            with self.assertRaisesRegex(ValueError,'consumed'):
                ledger.claim('renamed-dataset','final','different-config',['source:abc'])
            self.assertTrue(ledger.evaluated('dataset','validation'))

    def test_ranker_uses_only_finite_training_rows(self):
        rows=[dict(split='train',features=[1.,0.],useful=False),dict(split='train',features=[1.,1.],useful=True)]
        first=fit_ranker(rows);second=fit_ranker(rows)
        self.assertEqual(first['weights'],second['weights'])
        self.assertGreater(first['weights'][1],0)
        for bad in [dict(rows[0],split='validation'),dict(rows[0],features=[float('nan'),0])]:
            with self.assertRaises(ValueError):fit_ranker([bad])

    def rows(self):
        return [dict(project=p,mode=m,repeat=0,status='checked',checked_plan_success=True,
                     planning_ns=100 if m=='deterministic' else 50,runtime_ns=100,
                     unoptimized_runtime_ns=120)for p in ['one','two','three']for m in MODES]

    def test_project_blocked_gain_and_runtime_regression_are_separate(self):
        rows=self.rows();self.assertTrue(evaluate(rows)['ranker']['statistical_gate'])
        next(r for r in rows if r['mode']=='ranker')['runtime_ns']=110
        self.assertFalse(evaluate(rows)['ranker']['statistical_gate'])

    def test_failures_cannot_be_dropped_or_counted_as_fast_successes(self):
        rows=self.rows();bad=next(r for r in rows if r['mode']=='llm');bad.update(status='failed',checked_plan_success=False,planning_ns=1)
        report=evaluate(rows)['llm'];self.assertFalse(report['statistical_gate']);self.assertLess(report['checked_success_gain'],0)
        rows=[r for r in self.rows()if not(r['project']=='one'and r['mode']=='retrieval')]
        self.assertFalse(evaluate(rows)['retrieval']['statistical_gate'])

    def test_checked_success_gain_is_not_impossible_when_baseline_exhausts_budget(self):
        rows=self.rows();base=next(r for r in rows if r['project']=='one'and r['mode']=='deterministic')
        base.update(status='failed',checked_plan_success=False)
        self.assertTrue(evaluate(rows)['ranker']['statistical_gate'])

    def test_private_index_mutations_never_change_the_base(self):
        with tempfile.TemporaryDirectory() as directory:
            old=Path(directory)/'base.sqlite';new=Path(directory)/'private.sqlite'
            with sqlite3.connect(old)as db:db.execute('CREATE TABLE snapshots(id TEXT)');db.execute('INSERT INTO snapshots VALUES("base")')
            original=file_hash(old);copy_index(old,new)
            with sqlite3.connect(new)as db:db.execute('INSERT INTO snapshots VALUES("private")')
            self.assertEqual(file_hash(old),original)
            with sqlite3.connect(old)as db:self.assertEqual(db.execute('SELECT COUNT(*)FROM snapshots').fetchone()[0],1)

    def test_compiler_budget_is_shared_across_subprocesses(self):
        with tempfile.TemporaryDirectory()as directory:
            root=Path(directory);counter=root/'counter.sqlite';fake=root/'compiler'
            fake.write_text('#!'+sys.executable+'\nprint("checked")\n');fake.chmod(0o755)
            with sqlite3.connect(counter)as db:
                db.execute('CREATE TABLE budget(quota INTEGER,used INTEGER,deadline REAL)')
                db.execute('INSERT INTO budget VALUES(1,0,?)',(time.monotonic()+30,))
                db.execute('CREATE TABLE requests(command TEXT,created REAL)')
            env=dict(os.environ,INK_BENCH_COMPILER=str(fake),INK_BENCH_COUNTER=str(counter))
            command=[sys.executable,'-m','ink_planner.learning_compiler_proxy','check-core']
            first=subprocess.run(command,env=env,capture_output=True,text=True)
            second=subprocess.run(command,env=env,capture_output=True,text=True)
            self.assertEqual(first.returncode,0,first.stderr);self.assertEqual(second.returncode,75)
            with sqlite3.connect(counter)as db:self.assertEqual(db.execute('SELECT used FROM budget').fetchone()[0],1)

    def test_streamed_checker_requests_consume_the_same_budget(self):
        with tempfile.TemporaryDirectory()as directory:
            root=Path(directory);counter=root/'counter.sqlite';fake=root/'compiler'
            fake.write_text('#!'+sys.executable+'\nimport sys\nprint("ready",flush=True)\nfor line in sys.stdin:print("checked",flush=True)\n');fake.chmod(0o755)
            with sqlite3.connect(counter)as db:
                db.execute('CREATE TABLE budget(quota INTEGER,used INTEGER,deadline REAL)')
                db.execute('INSERT INTO budget VALUES(2,0,?)',(time.monotonic()+30,))
                db.execute('CREATE TABLE requests(command TEXT,created REAL)')
            env=dict(os.environ,INK_BENCH_COMPILER=str(fake),INK_BENCH_COUNTER=str(counter))
            run=subprocess.run([sys.executable,'-m','ink_planner.learning_compiler_proxy','plan-session'],
                input='{}\n{}\n',env=env,capture_output=True,text=True)
            self.assertEqual(run.returncode,75,run.stderr)
            with sqlite3.connect(counter)as db:self.assertEqual(db.execute('SELECT used FROM budget').fetchone()[0],2)

    def test_native_meter_enforces_the_same_stream_budget(self):
        import shutil
        if not shutil.which('cc'):self.skipTest('native budget meter requires cc and sqlite3 headers')
        with tempfile.TemporaryDirectory()as directory:
            root=Path(directory);counter=root/'counter.sqlite';fake=root/'compiler';meter=root/'meter'
            source=Path(__file__).resolve().parents[1]/'ink_planner/learning_compiler_meter.c'
            build=subprocess.run(['cc','-O2','-std=c11',str(source),'-lsqlite3','-o',str(meter)],capture_output=True,text=True)
            self.assertEqual(build.returncode,0,build.stderr)
            fake.write_text('#!'+sys.executable+'\nimport sys\nprint("ready",flush=True)\nfor line in sys.stdin:print("checked",flush=True)\n');fake.chmod(0o755)
            with sqlite3.connect(counter)as db:
                db.execute('CREATE TABLE budget(quota INTEGER,used INTEGER,deadline REAL)')
                db.execute('INSERT INTO budget VALUES(2,0,?)',(time.monotonic()+30,))
                db.execute('CREATE TABLE requests(command TEXT,created REAL)')
            env=dict(os.environ,INK_BENCH_COMPILER=str(fake),INK_BENCH_COUNTER=str(counter))
            run=subprocess.run([str(meter),'plan-session'],input='{}\n{}\n',env=env,capture_output=True,text=True)
            self.assertEqual(run.returncode,75,run.stderr)
            with sqlite3.connect(counter)as db:self.assertEqual(db.execute('SELECT used FROM budget').fetchone()[0],2)

    def test_execution_interception_preserves_the_actual_compiler_identity(self):
        import shutil
        if not shutil.which('cc'):self.skipTest('native meter requires cc')
        from ink_knowledge import Store
        with tempfile.TemporaryDirectory()as directory:
            root=Path(directory);source=Store.publish(root/'base',[])
            snapshot=root/'snapshot.json';write(snapshot,source.snapshot)
            fake=root/'real-compiler';fake.write_text('#!'+sys.executable+'\nprint("checked")\n');fake.chmod(0o755)
            meter=root/'meter';package=Path(__file__).resolve().parents[1]/'ink_planner'
            build=subprocess.run(['cc','-O2','-std=c11',str(package/'learning_compiler_meter.c'),'-lsqlite3','-o',str(meter)],capture_output=True,text=True)
            self.assertEqual(build.returncode,0,build.stderr)
            counter=root/'counter.sqlite'
            with sqlite3.connect(counter)as db:
                db.execute('CREATE TABLE budget(quota INTEGER,used INTEGER,deadline REAL)')
                db.execute('INSERT INTO budget VALUES(1,0,?)',(time.monotonic()+30,))
                db.execute('CREATE TABLE requests(command TEXT,created REAL)')
            env=dict(os.environ,INK_BENCH_COMPILER=str(fake),INK_BENCH_METER=str(meter),INK_BENCH_COUNTER=str(counter),
                INK_BENCH_BASE_STORE=str(source.root),INK_BENCH_BASE_SNAPSHOT=str(snapshot),INK_BENCH_PRIVATE_STORE=str(root/'private'),
                PYTHONPATH=str(package/'learning_bootstrap')+os.pathsep+os.environ.get('PYTHONPATH',''))
            code='import subprocess,sys,hashlib;from pathlib import Path;r=subprocess.run([sys.argv[1],"check-core"],capture_output=True,text=True);print(r.stdout.strip());print(hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest());sys.exit(r.returncode)'
            result=subprocess.run([sys.executable,'-c',code,str(fake)],env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.splitlines(),['checked',file_hash(fake)])
            with sqlite3.connect(counter)as db:self.assertEqual(db.execute('SELECT used FROM budget').fetchone()[0],1)

    def test_rejected_model_proof_is_repaired_and_freshly_replayed(self):
        compiler=os.environ.get('INK_COMPILER')
        if not compiler:self.skipTest('real proof-repair control requires INK_COMPILER')
        script=Path(__file__).with_name('learning_repair_control.py')
        result=subprocess.run([sys.executable,str(script),compiler],capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stderr)
        receipt=json.loads(result.stdout)
        self.assertTrue(receipt['false_proof_rejected']);self.assertTrue(receipt['full_plan_freshly_checked'])


if __name__=='__main__':unittest.main()
