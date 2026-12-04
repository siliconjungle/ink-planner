"""Selection policy/resource accounting tests, not performance evidence."""
import copy
import unittest
from ink_planner.execution_lifecycle import expand, migration_phase, KIND
from ink_planner.representation_selection import rank, phase_workload


class Observations:
    def __init__(self, rows):
        self.rows = rows

    def observations(self, program, plans, target, workload):
        return [r for r in self.rows if r['program'] == program and r['plan'] in plans
                and r['target'] == target and r['workload'] == workload]


def step(sid, role, domain='host', *, uses=(), allocate=(), release=(), count=1):
    return dict(id=sid, role=role, domain=domain, phase=sid, count=count,
                uses=list(uses), allocate=list(allocate), release=list(release))


def fixture(calls=1):
    cpu = dict(resources={r: dict(domain='host', bytes=64) for r in ('input', 'output')}, steps=[
        step('check', 'check'), step('compile', 'compile'),
        step('setup', 'setup', allocate=('input', 'output')),
        step('compute', 'compute', uses=('input', 'output'), count=calls),
        step('output', 'output', uses=('output',)),
        step('teardown', 'teardown', release=('input', 'output'))])
    gpu = copy.deepcopy(cpu)
    gpu['resources'].update({r: dict(domain='device', bytes=64) for r in ('resident', 'result')})
    gpu['steps'][3:4] = [
        step('upload', 'transfer', 'device', uses=('input',), allocate=('resident', 'result')),
        step('dispatch', 'dispatch', 'device', uses=('resident', 'result'), count=calls),
        step('compute', 'compute', 'device', uses=('resident', 'result'), count=calls),
        step('readback', 'transfer', uses=('result', 'output')),
        step('release', 'release', 'device', release=('resident', 'result'))]
    return dict(schema=2, kind=KIND, preparation='cold', variants=dict(cpu=cpu, gpu=gpu), buffer_limits={})


class ExecutionLifecycle(unittest.TestCase):
    def acquire(self, profile, overrides=None):
        counts, _ = expand(profile, ['cpu', 'gpu'], 'cpu')
        rows = []
        for plan, phases in counts.items():
            for phase in phases:
                name = phase.split(':', 1)[1]
                ns = (overrides or {}).get((plan, name), 1)
                rows.append(dict(program='source', plan=plan, target={},
                                 workload=phase_workload({'distribution': 'fixture'}, phase),
                                 metrics=dict(complete_call_ns=[str(ns)] * 3, peak_bytes=1000)))
        return rows

    def choose(self, profile, rows):
        return rank(Observations(rows), 'source', ['cpu', 'gpu'], {},
                    {'distribution': 'fixture'}, profile, 'cpu', sample_guard=True)

    def test_fast_kernel_loses_after_transport_but_residency_can_pay(self):
        prices = {('cpu', 'compute'): 20, ('gpu', 'compute'): 1,
                  ('gpu', 'upload'): 100, ('gpu', 'readback'): 100}
        short = fixture()
        self.assertEqual(self.choose(short, self.acquire(short, prices))[0], 'cpu')
        repeated = fixture(64)
        winner, receipt = self.choose(repeated, self.acquire(repeated, prices))
        self.assertEqual(winner, 'gpu')
        phases = receipt['execution_lifecycle']['variants']['gpu']['phases']
        self.assertEqual(next(n for p, n in phases.items() if p.endswith(':upload')), 1)
        self.assertEqual(next(n for p, n in phases.items() if p.endswith(':compute')), 64)

    def test_alias_uses_do_not_duplicate_live_allocations_and_overlap_is_charged(self):
        profile = fixture(64)
        _, result = expand(profile, ['cpu', 'gpu'], 'cpu')
        self.assertEqual(result['variants']['gpu']['buffer_peak_bytes'], dict(host=128, device=128))
        profile['buffer_limits'] = dict(device=127)
        rows = self.acquire(profile, {('cpu', 'compute'): 1000})
        winner, receipt = self.choose(profile, rows)
        self.assertEqual(winner, 'cpu')
        self.assertIn('live buffers exceed', receipt['excluded']['gpu'])

    def test_changed_lifetime_cannot_reuse_prior_phase_observations(self):
        profile = fixture(64)
        rows = self.acquire(profile, {('cpu', 'compute'): 1000})
        self.assertEqual(self.choose(profile, rows)[0], 'gpu')
        profile['variants']['gpu']['steps'][4]['count'] += 1
        winner, receipt = self.choose(profile, rows)
        self.assertEqual(winner, 'cpu')
        self.assertIn('missing phases', receipt['excluded']['gpu'])

    def test_unknown_sizes_do_not_become_zero_and_baseline_constraints_fail(self):
        profile = fixture(64)
        profile['variants']['gpu']['resources']['resident']['bytes'] = None
        profile['buffer_limits'] = dict(device=1024)
        _, result = expand(profile, ['cpu', 'gpu'], 'cpu')
        self.assertIsNone(result['variants']['gpu']['buffer_peak_bytes']['device'])
        self.assertIn('unknown', result['excluded']['gpu'])
        profile['buffer_limits']['host'] = 1
        with self.assertRaisesRegex(ValueError, 'baseline'):
            expand(profile, ['cpu', 'gpu'], 'cpu')

    def test_cross_domain_use_missing_work_leaks_and_reuse_reject(self):
        invalid = []
        profile = fixture(); profile['variants']['gpu']['steps'][-2]['uses'] = ['result']; invalid.append(profile)
        profile = fixture(); profile['variants']['cpu']['steps'].pop(1); invalid.append(profile)
        profile = fixture(); profile['variants']['cpu']['steps'][-1]['release'] = ['input']; invalid.append(profile)
        profile = fixture(); profile['variants']['cpu']['steps'][3]['allocate'] = ['input']; invalid.append(profile)
        profile = fixture(); profile['variants']['cpu']['steps'][0]['count'] = 0; invalid.append(profile)
        for profile in invalid:
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                expand(profile, ['cpu', 'gpu'], 'cpu')

    def test_prepared_boundary_is_explicit_and_zero_work_has_no_allocations(self):
        profile = fixture(); profile['preparation'] = 'prepared'
        for variant in profile['variants'].values():
            for s in variant['steps'][:2]: s['count'] = 0
        counts, _ = expand(profile, ['cpu', 'gpu'], 'cpu')
        self.assertFalse(any(p.endswith(':check') or p.endswith(':compile') for p in counts['cpu']))
        profile['variants']['cpu']['steps'][0]['allocate'] = ['input']
        with self.assertRaises(ValueError):
            expand(profile, ['cpu', 'gpu'], 'cpu')

    def test_execution_profiles_require_sample_guard_without_an_extra_opt_in(self):
        profile = fixture(64)
        rows = self.acquire(profile, {('cpu', 'compute'): 1000})
        for row in rows:
            if row['plan'] == 'gpu': row['metrics']['complete_call_ns'] = ['1']
        winner, receipt = rank(Observations(rows), 'source', ['cpu', 'gpu'], {},
                               {'distribution': 'fixture'}, profile, 'cpu')
        self.assertEqual(winner, 'cpu')
        self.assertIn('insufficient', receipt['uncertainty_guard']['excluded']['gpu'])

    def test_migration_prices_bind_both_lifetimes_and_bridge(self):
        profile = fixture(64)
        _, receipt = expand(profile, ['cpu', 'gpu'], 'cpu')
        phase = migration_phase(receipt, 'cpu', 'gpu', 'checked-bridge')
        self.assertNotEqual(phase, migration_phase(receipt, 'cpu', 'gpu', 'other-bridge'))
        profile['variants']['gpu']['resources']['resident']['bytes'] = 128
        _, changed = expand(profile, ['cpu', 'gpu'], 'cpu')
        self.assertNotEqual(phase, migration_phase(changed, 'cpu', 'gpu', 'checked-bridge'))
        rows = self.acquire(profile, {('cpu', 'compute'): 1000})
        rows.append(dict(program='source', plan='gpu', target={},
                         workload=phase_workload({'distribution': 'fixture'}, phase),
                         metrics=dict(complete_call_ns=['1'] * 3, peak_bytes=1000)))
        winner, result = rank(Observations(rows), 'source', ['cpu', 'gpu'], {},
                              {'distribution': 'fixture'}, profile, 'cpu', migration_count=1,
                              migration_phases={'gpu': 'checked-bridge'})
        self.assertEqual(winner, 'cpu')
        self.assertIn('missing phases', result['excluded']['gpu'])


if __name__ == '__main__':
    unittest.main()
