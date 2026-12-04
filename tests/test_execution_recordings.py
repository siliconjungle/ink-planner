"""Recording admission/selection policy tests; timings are synthetic."""
import copy
import unittest
from ink_planner.execution_recordings import import_recordings
from ink_planner.representation_selection import rank

BASE='a'*64
FAST='b'*64
PROGRAM='c'*64
TARGET=dict(hardware='test',driver='test',toolchain='test',backend='test',bridge='test')
WORKLOAD=dict(shape={},distribution='policy fixture',concurrency=1,residency='prepared')

def recording(plan,price):
    steps=[];samples=[]
    for role in ['check','compile','setup','compute','output','teardown','dispatch']:
        count=0 if role in ('check','compile')else 1
        steps.append(dict(id=role,role=role,phase=role,domain='host',count=count,uses=[],allocate=[],release=[]))
        if count:samples.append(dict(phase=role,ns=str(price)))
    return dict(recording=dict(schema=1,kind='ink-execution-recording-v1',scope=plan,preparation='prepared',
        variant=dict(resources={},steps=steps),samples=samples,elapsed_ns=str(5*price),disclosure='fixture'),peak_bytes=1000,description='synthetic')

class Observations:
    def __init__(self,rows):self.rows=rows
    def observations(self,program,plans,target,workload):
        return [r for r in self.rows if r['program']==program and r['plan']in plans and r['target']==target and r['workload']==workload]

class Recordings(unittest.TestCase):
    def fixture(self):return [recording(plan,price)for _ in range(3)for plan,price in [(BASE,100),(FAST,20)]]
    def load(self,records):return import_recordings(records,PROGRAM,[BASE,FAST],TARGET,WORKLOAD,BASE)
    def test_complete_recordings_use_existing_guard_and_missing_cost_keeps_baseline(self):
        profile,rows,receipt=self.load(self.fixture())
        choose=lambda observations:rank(Observations(observations),PROGRAM,[BASE,FAST],TARGET,WORKLOAD,profile,BASE)
        self.assertEqual(choose(rows)[0],FAST)
        self.assertEqual(choose([r for r in rows if not(r['plan']==FAST and r['workload']['distribution']['phase'].endswith(':output'))])[0],BASE)
        self.assertEqual(choose(rows[:10])[0],BASE)
        self.assertEqual(receipt['variants'][BASE]['buffer_peak_bytes']['host'],0)
    def test_changed_scope_lifetime_partial_elapsed_and_missing_phase_reject(self):
        cases=[]
        records=self.fixture();records[0]['recording']['scope']='d'*64;cases.append(records)
        records=self.fixture();records[0]['recording']['elapsed_ns']='1';cases.append(records)
        records=self.fixture();records[0]['recording']['samples'].pop();records[0]['recording']['elapsed_ns']='400';cases.append(records)
        records=self.fixture();records[0]['recording']['variant']['steps'][-1]['phase']='changed';cases.append(records)
        records=self.fixture();records[0]['recording']['variant']['steps'][3]['count']=2;cases.append(records)
        for records in cases:
            with self.subTest(records=records),self.assertRaises(ValueError):self.load(records)
    def test_unknown_carriers_stay_unknown_and_do_not_become_rss(self):
        records=self.fixture()
        for item in records:
            value=item['recording']['variant'];value['resources']['input']=dict(domain='host',bytes=None)
            value['steps'][2]['allocate']=['input'];value['steps'][3]['uses']=['input'];value['steps'][5]['release']=['input']
        profile,rows,receipt=self.load(records)
        self.assertIsNone(receipt['variants'][FAST]['buffer_peak_bytes']['host'])
        self.assertTrue(all(r['metrics']['peak_bytes']==1000 for r in rows))
        with self.assertRaisesRegex(ValueError,'baseline'):
            import_recordings(records,PROGRAM,[BASE,FAST],TARGET,WORKLOAD,BASE,buffer_limits={'host':10000})
    def test_mixed_preparation_and_malformed_metrics_cannot_publish(self):
        records=self.fixture();records[-1]['recording']['preparation']='cold'
        with self.assertRaisesRegex(ValueError,'preparation'):self.load(records)
        records=self.fixture();records[-1]['peak_bytes']=-1
        with self.assertRaisesRegex(ValueError,'memory'):self.load(records)

if __name__=='__main__':unittest.main()
