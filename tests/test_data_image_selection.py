"""Real compiler selection and complete-bundle execution, including losing cases."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from ink_planner.data_image_selection import measure, select


class DataImageSelection(unittest.TestCase):
    def test_complete_bundle_objective_preserves_interface_and_fresh_values(self):
        root = Path(__file__).resolve().parents[2]
        compiler = Path(os.environ.get('INK_COMPILER', root/'target/debug/ink'))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory/'source.ink'
            for count in (8, 16384):
                values = [(4294967287 + 13*i) & 4294967295 for i in range(count)]
                source.write_text('module assets;fn asset()->List<u32>{return ' + json.dumps(values) + ';}fn control(x:u32)->u32{return x+1;}')
                output = directory/str(count)
                receipt = select(compiler, source, root/'knowledge/libraries/procedural_words.ink', output, candidates=4)
                chosen = next(r for r in receipt['candidates'] if r['name'] == receipt['selected'])
                self.assertEqual(chosen['objective_bytes'], sum(len(gzip.compress(p.read_bytes(), compresslevel=9, mtime=0)) for p in (output/'bundle').iterdir()))
                self.assertEqual(measure(output/'bundle', 'gzip-9')['binding'], receipt['binding'])
                self.assertLessEqual(receipt['selected_bytes'], receipt['baseline_bytes'])
                if count == 8:
                    self.assertEqual(receipt['selected'], 'ordinary')
                else:
                    self.assertNotEqual(receipt['selected'], 'ordinary')
                    self.assertGreater(len(chosen['files']), 2)
                    self.assertTrue(chosen['packet'])
                script = "import assert from 'node:assert/strict';import * as m from " + json.dumps((output/'bundle/program.mjs').as_uri()) + ";import * as b from " + json.dumps((output/'builds/ordinary/program.mjs').as_uri()) + ';'
                script += 'assert.deepEqual(m.metadata,b.metadata);assert.deepEqual(Object.keys(m).sort(),Object.keys(b).sort());assert.equal(m.functions.control(4294967295),0);const a=m.functions.asset();assert.deepEqual(a,' + json.dumps(values) + ');a.fill(7);assert.deepEqual(m.functions.asset(),b.functions.asset());'
                result = subprocess.run(['node', '--input-type=module', '-e', script], capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unsupported_optional_discovery_retains_ordinary_stateful_module(self):
        root = Path(__file__).resolve().parents[2]
        compiler = Path(os.environ.get('INK_COMPILER', root/'target/debug/ink'))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory/'source.ink'
            source.write_text('module stateful;state value:u64=0;query get()->u64 reads(value){return value;}')
            receipt = select(compiler, source, root/'knowledge/libraries/procedural_words.ink', directory/'selection')
            self.assertEqual(receipt['selected'], 'ordinary')
            self.assertEqual(receipt['selected_bytes'], receipt['baseline_bytes'])
            self.assertTrue(receipt['rejected'])
            self.assertTrue((directory/'selection/bundle/program.mjs').is_file())

    def test_measurement_includes_sidecars_and_rejects_unaccounted_directories(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory/'main.mjs').write_bytes(b'x')
            first = measure(directory, 'raw')
            (directory/'main.mjs.plan.json').write_bytes(b'sidecar')
            second = measure(directory, 'raw')
            self.assertEqual(second['objective_bytes'], 8)
            self.assertNotEqual(first['binding'], second['binding'])
            (directory/'nested').mkdir()
            with self.assertRaises(ValueError):
                measure(directory, 'raw')


if __name__ == '__main__':
    unittest.main()
