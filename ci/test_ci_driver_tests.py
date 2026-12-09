#!/usr/bin/env python3
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / 'ci/driver-tests.py'
PASS = 'import sys\nfrom pathlib import Path\nprint("ran", Path(__file__).name, sys.flags.isolated, flush=True)\n'
FAIL = PASS + 'sys.exit(3)\n'
KILLED = PASS + 'import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n'


class DriverTests(unittest.TestCase):
    def run_on(self, files):
        with tempfile.TemporaryDirectory(prefix='openwiz-driver-tests-') as temporary:
            root = Path(temporary)
            for path, text in files.items():
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(text)
            return subprocess.run([sys.executable, '-I', str(RUNNER), '--root', str(root)],
                                  capture_output=True, text=True, timeout=60)

    def test_every_folders_tests_run_once_in_name_order(self):
        result = self.run_on({'adapters/zed/driver': '', 'adapters/zed/test_driver.py': PASS,
                              'adapters/abc/driver': '', 'adapters/abc/test_driver.py': PASS,
                              'adapters/abc/test_rows.py': PASS, 'adapters/abc/helper.py': FAIL,
                              'adapters/abc/fixtures/test_fake.py': FAIL,
                              'adapters/note/README.md': 'no driver yet', 'adapters/test_stray.py': FAIL})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            '== adapters/abc/test_driver.py', 'ran test_driver.py 1', '== adapters/abc/test_rows.py',
            'ran test_rows.py 1', '== adapters/zed/test_driver.py', 'ran test_driver.py 1',
            'driver-tests: ok (3 test files)'])

    def test_a_failing_test_fails_the_run_and_the_rest_still_run(self):
        for text in (FAIL, KILLED):
            for first, last in ((text, PASS), (PASS, text)):
                result = self.run_on({'adapters/abc/driver': '', 'adapters/abc/test_driver.py': first,
                                      'adapters/zed/driver': '', 'adapters/zed/test_driver.py': last})
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout.count('ran test_driver.py 1\n'), 2)
                name = 'abc' if first == text else 'zed'
                self.assertEqual(result.stderr, f'driver-tests: failed: adapters/{name}/test_driver.py\n')

    def test_a_driver_folder_without_test_driver_fails_and_is_named(self):
        for extra in ({}, {'adapters/bare/test_other.py': PASS}, {'adapters/bare/test_driver.py/x': ''}):
            result = self.run_on({'adapters/bare/driver': '', 'adapters/abc/driver': '',
                                  'adapters/abc/test_driver.py': PASS, **extra})
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stderr, 'driver-tests: failed: adapters/bare has a driver and no test_driver.py\n')
            self.assertEqual(result.stdout.count('ran test_driver.py 1\n'), 1)

    def test_nothing_to_run_fails(self):
        for files in ({}, {'adapters/note/README.md': ''}):
            result = self.run_on(files)
            self.assertEqual((result.returncode, result.stderr), (1, 'driver-tests: failed: no driver test found\n'))

    def test_known_slow_suites_submit_first_while_output_stays_in_name_order(self):
        with tempfile.TemporaryDirectory(prefix='openwiz-driver-order-') as temporary:
            root = Path(temporary)
            order = root / 'order.log'
            recorder = (
                'from pathlib import Path\n'
                f'with Path({str(order)!r}).open("a") as f:\n'
                '    f.write(Path(__file__).parent.name + "/" + Path(__file__).name + "\\n")\n'
                'print("ran", Path(__file__).parent.name, Path(__file__).name, flush=True)\n'
            )
            for path in (
                'adapters/aaa/driver', 'adapters/aaa/test_driver.py',
                'adapters/boat/driver', 'adapters/boat/test_driver.py',
                'adapters/local/driver', 'adapters/local/test_driver.py',
                'adapters/local/test_harnesses.py',
            ):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('' if path.endswith('/driver') else recorder)
            result = subprocess.run(
                [sys.executable, '-I', str(RUNNER), '--root', str(root), '--jobs', '1'],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(order.read_text().splitlines(), [
                'local/test_driver.py',
                'local/test_harnesses.py',
                'boat/test_driver.py',
                'aaa/test_driver.py',
            ])
            self.assertEqual([line for line in result.stdout.splitlines() if line.startswith('== ')], [
                '== adapters/aaa/test_driver.py',
                '== adapters/boat/test_driver.py',
                '== adapters/local/test_driver.py',
                '== adapters/local/test_harnesses.py',
            ])

    def test_fake_http_servers_pass_short_poll_interval(self):
        bare = re.compile(r'threading\.Thread\([^)]*target=[^,\)]*serve_forever[^)]*\)')
        targets = [
            ROOT / 'kernel/driver-kit/kit.py',
            *sorted(ROOT.glob('adapters/*/fixtures/fake_*.py')),
        ]
        self.assertGreaterEqual(len(targets), 5)
        for path in targets:
            text = path.read_text(encoding='utf-8')
            for match in bare.finditer(text):
                self.assertIn('poll_interval', match.group(0), f'{path} omits poll_interval: {match.group(0)}')

    def test_local_harnesses_parallel_rows_preserves_order_and_fails_closed(self):
        harnesses_runner = ROOT / 'adapters/local/test_harnesses.py'
        fixtures_rows = ROOT / 'adapters/local/fixtures/rows'
        with tempfile.TemporaryDirectory(prefix='openwiz-harnesses-rows-') as temporary:
            rows = Path(temporary)
            shutil.copytree(fixtures_rows / 'row-missing', rows / 'zzz-missing')
            shutil.copytree(fixtures_rows / 'claude', rows / 'aaa-claude')
            result = subprocess.run(
                [sys.executable, '-I', str(harnesses_runner), '--rows', str(rows)],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(result.returncode, 1)
            lines = result.stdout.splitlines()
            self.assertEqual(len(lines), 2, lines)
            self.assertTrue(lines[0].startswith('fail aaa-claude:'), lines)
            self.assertTrue(lines[1].startswith('fail zzz-missing:'), lines)

    def _load_test_harnesses(self):
        spec = importlib.util.spec_from_file_location('openwiz_test_harnesses', ROOT / 'adapters/local/test_harnesses.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_throwaway_machine_wake_waits_for_woken_record_before_stop(self):
        runner = self._load_test_harnesses()
        rows = str(ROOT / 'adapters/local/harnesses')
        goose_fake = str(ROOT / 'adapters/local/harnesses/goose/fake')
        with tempfile.TemporaryDirectory(prefix='openwiz-wake-slow-') as temporary:
            slow_fake = Path(temporary) / 'slow-goose'
            slow_fake.write_text(
                f'#!{sys.executable} -I\n'
                'import os, sys, time\n'
                'if "--resume" in sys.argv[1:]:\n'
                '    time.sleep(0.25)\n'
                f'os.execv({goose_fake!r}, [{goose_fake!r}] + sys.argv[1:])\n',
                encoding='utf-8',
            )
            os.chmod(slow_fake, 0o700)
            with runner.ThrowawayMachine(rows, 'goose', 'goose', str(slow_fake), 'auto', ['GOOSE_MODE']) as env:
                code, out = env.start(FAKE_CLI_RECORD_ONLY='1', GOOSE_MODE='approve')
                self.assertEqual(code, 0, out)
                woke = env.driver('wake', out)
                self.assertEqual(woke[0], 0, woke)
                env.driver('stop', out)
                turns = env.records()
                self.assertEqual(len(turns), 2, turns)
                self.assertEqual(turns[0]['turn'], 'first')
                self.assertEqual(turns[1]['turn'], 'woken')
                self.assertEqual(turns[1]['session'], turns[0]['session'])

    def test_throwaway_machine_records_tolerates_missing_or_partial_write_and_keeps_existing_data(self):
        runner = self._load_test_harnesses()
        rows = str(ROOT / 'adapters/local/harnesses')
        goose_fake = str(ROOT / 'adapters/local/harnesses/goose/fake')
        with runner.ThrowawayMachine(rows, 'goose', 'goose', goose_fake, 'auto', ['GOOSE_MODE']) as env:
            self.assertEqual(env.records(), [])
            self.assertFalse(Path(env.record).exists())
            first = {'turn': 'first', 'session': '0b8f2c1e-5d4a-4c3b-9a2f-6e7d8c9b0a1f'}
            second = {'turn': 'woken', 'session': '0b8f2c1e-5d4a-4c3b-9a2f-6e7d8c9b0a1f'}
            partial = json.dumps(first) + '\n' + json.dumps(second)[:12]
            Path(env.record).write_text(partial, encoding='utf-8')
            self.assertEqual(env.records(), [first])
            self.assertEqual(Path(env.record).read_text(encoding='utf-8'), partial)
            Path(env.record).write_text(json.dumps(first) + '\n' + json.dumps(second) + '\n', encoding='utf-8')
            self.assertEqual(env.records(), [first, second])


if __name__ == '__main__':
    unittest.main()
