import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ink_knowledge import identity
from ink_planner.measurement_cache import binding, load, save


class TimingCohorts(unittest.TestCase):
    def fixture(self):
        artifacts = [dict(measurement='base', artifact_sha256='a'*64),
                     dict(measurement='candidate', artifact_sha256='b'*64)]
        phases = {'small': [dict(function='run', args=[-0.0], expected=0)],
                  'large': [dict(function='run', args=[2048], expected=7)]}
        bound = binding('source', dict(engine='node', host='host'), artifacts, phases, {}, 2)
        report = dict(schema=1, processes=2, input_fingerprints=['f'*64], rejected=[], rows=[], module_load=[])
        for a in artifacts:
            for process in range(2):
                report['module_load'].append(dict(measurement=a['measurement'], process=process,
                                                 module_load_ms='0.25', validation_ms='1.5'))
                for phase in phases:
                    report['rows'].append(dict(measurement=a['measurement'], process=process, phase=phase,
                                              complete_call_ns=['100']*11, peak_rss_bytes=123456,
                                              phase_calls=1,calls_per_sample=16))
        return artifacts, phases, bound, report

    def test_proof_ids_can_change_without_repairing_or_pooling_timing_samples(self):
        artifacts, _, bound, report = self.fixture()
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(save(root, bound, artifacts, report))
            replacements = [dict(a, measurement=a['measurement']+'-new-proof') for a in artifacts]
            restored, metadata = load(root, bound, replacements)
            self.assertTrue(metadata['hit'])
            for old, new in zip(report['rows'], restored['rows']):
                self.assertEqual(new, dict(old, measurement=old['measurement']+'-new-proof'))
            self.assertEqual(restored['processes'], 2)
            self.assertEqual(report['rows'][0]['measurement'], 'base')

    def test_exact_inputs_artifacts_engine_and_policy_invalidate(self):
        artifacts, phases, bound, report = self.fixture()
        with tempfile.TemporaryDirectory() as root:
            save(root, bound, artifacts, report)
            for change in [dict(source='changed'), dict(target={'engine':'new'}), dict(controls={'rounds':9}),
                           dict(processes=1), dict(workload={'distribution':'new'})]:
                with self.subTest(change=change):
                    self.assertIsNone(load(root, dict(bound, **change), artifacts))
            changed = copy.deepcopy(phases); changed['small'][0]['args'] = [0.0]
            fresh = binding('source', bound['target'], artifacts, changed, {}, 2)
            self.assertNotEqual(fresh, bound)
            self.assertIsNone(load(root, fresh, artifacts))
            self.assertIsNone(binding('source', {}, [artifacts[0], artifacts[0]], phases, {}, 2))

    def test_incomplete_stale_and_malformed_cohorts_retry(self):
        artifacts, _, bound, report = self.fixture()
        with tempfile.TemporaryDirectory() as root:
            mutations = [lambda r:r['rows'].pop(),
                         lambda r:r['rows'].append(r['rows'][0]),
                         lambda r:r['rows'][0].update(complete_call_ns=['0']*11),
                         lambda r:r['rows'][0].update(complete_call_ns=['100']*9),
                         lambda r:r['module_load'].pop(),
                         lambda r:r['module_load'][0].update(setup_ns=-1),
                         lambda r:r['rows'][0].update(phase_calls=0),
                         lambda r:r['module_load'][0].update(module_load_ms='NaN'),
                         lambda r:r['module_load'][0].update(module_load_ms='1e999999999'),
                         lambda r:r.update(rejected=[dict(measurement='candidate',reason='thrown error')]),
                         lambda r:r.update(rows=[x for x in r['rows'] if x['phase']!='small'])]
            for mutate in mutations:
                with self.subTest(mutation=mutations.index(mutate)):
                    bad = copy.deepcopy(report); mutate(bad)
                    self.assertIsNone(save(root, bound, artifacts, bad))
            save(root, bound, artifacts, report)
            path = Path(root)/'measurement-cache'/(identity(bound)+'.json')
            value = json.loads(path.read_text()); value['created_unix'] = 0
            path.write_text(json.dumps(value))
            self.assertIsNone(load(root, bound, artifacts))
            path.write_text('{')
            self.assertIsNone(load(root, bound, artifacts))

    def test_optional_storage_failure_does_not_fail_the_acquisition(self):
        artifacts, _, bound, report = self.fixture()
        with patch('ink_planner.measurement_cache.write_hint', return_value=False):
            self.assertFalse(save('unused', bound, artifacts, report))
