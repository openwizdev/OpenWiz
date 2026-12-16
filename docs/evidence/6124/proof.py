import importlib.util
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True


class Scheduling(unittest.TestCase):
    def test_sprites(self):
        runner = runpy.run_path('ci/driver-tests.py')
        path = Path('adapters/sprites/test_driver.py')
        spec = importlib.util.spec_from_file_location('sprites', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        expected = [f'{cls}.{name}' for cls in ('Sprites', 'SkillInstall', 'Push')
                    for name in unittest.defaultTestLoader.getTestCaseNames(getattr(module, cls))]
        cases = runner['discover_unittest_cases'](path)
        self.assertIsNotNone(cases)
        self.assertCountEqual(cases, expected)
        units = runner['plan_units']([(str(path), path)], 8)
        self.assertEqual(len(units), 8)
        self.assertCountEqual([case for _, _, shard in units for case in shard], expected)
        print(f'{len(expected)} cases in eight shards')

    def test_rows(self):
        with tempfile.TemporaryDirectory(prefix="rows ' $ ") as directory:
            rows = Path(directory)
            def run(*args, jobs='1'):
                result = subprocess.run([sys.executable, '-I', 'adapters/local/test_harnesses.py', *args],
                                        env=dict(os.environ, OPENWIZ_HARNESS_JOBS=jobs),
                                        capture_output=True, timeout=120)
                return result.returncode, result.stdout

            select = ('--rows', directory)
            self.assertEqual(run(*select, '--jobs', '4', jobs='bad'), (0, b'\n'))
            for value in ('0', '-1', 'abc', ''):
                self.assertEqual(run(*select, '--jobs', value), (2, b''))
                self.assertEqual(run(*select, jobs=value), (2, b''))
            shutil.copytree('adapters/local/fixtures/rows/example', rows / 'example')
            sentinel = rows / 'keep'
            sentinel.write_bytes(b'unchanged')
            passed = (b"pass example: the contract, the folder, the kit's five checks, and the session, env, "
                      b"background process and effort checks\n")
            for failure in (False, True):
                if failure:
                    (rows / 'absent').mkdir()
                expected = (1, b'fail absent: row.json is missing\n' + passed) if failure else (0, passed)
                self.assertEqual(run('--jobs', '1', *select), expected)
                self.assertEqual(run(*select, '--jobs', '4'), expected)
            (rows / 'absent').rmdir()
            self.assertEqual(run(*select, jobs='4'), (0, passed))
            self.assertEqual(sentinel.read_bytes(), b'unchanged')


if __name__ == '__main__':
    unittest.main()
