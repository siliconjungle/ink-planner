"""Actual compiler replay of bounded unchanged-module data proposals."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from ink_planner.data_images import produce


class DataImages(unittest.TestCase):
    def test_discovery_combines_independent_sites_and_compiler_rechecks_generators(self):
        project = Path(__file__).resolve().parents[2]
        compiler = Path(os.environ.get('INK_COMPILER', project/'target/debug/ink')).resolve()
        library = project/'knowledge/libraries/procedural_words.ink'
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory/'source.ink'
            a = ','.join(str((4294967287 + 13*i) & 4294967295) for i in range(64))
            b = ','.join(str(i*17) for i in range(64))
            source.write_text('module assets;fn asset()->List<u32>{return [' + a + '];}'
                              'fn other()->List<u32>{return [' + b + '];}'
                              'fn untouched(x:u64)->u64{return x+1;}')
            output = directory/'candidates'
            index = produce(compiler, source, library, output)
            combined = next(entry for entry in index['candidates'] if entry['images'] == 2)
            packet = output/combined['packet']
            result = subprocess.run([str(compiler), 'build', str(source), '--target', 'javascript',
                                     '--data-images', str(packet), '-o', str(directory/'program.mjs')],
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            check = subprocess.run(['node', '--input-type=module', '-e',
                "import assert from 'node:assert/strict';import{functions as f}from" + json.dumps((directory/'program.mjs').as_uri()) + ';'
                + 'assert.deepEqual(f.asset(),[' + a + ']);assert.deepEqual(f.other(),[' + b + ']);assert.equal(f.untouched(7n),8n);'],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(check.returncode, 0, check.stderr)
            value = json.loads(packet.read_text())
            generator = output/value['images'][0]['generator_source']
            generator.write_text('module bad;fn make()->List<u32>{return [0];}')
            result = subprocess.run([str(compiler), 'build', str(source), '--target', 'javascript',
                                     '--data-images', str(packet), '-o', str(directory/'bad.mjs')],
                                    capture_output=True, text=True, timeout=60)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('complete value mismatch', result.stderr)
            self.assertFalse((directory/'bad.mjs').exists())


if __name__ == '__main__':
    unittest.main()
