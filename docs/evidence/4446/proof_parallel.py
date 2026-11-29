#!/usr/bin/env python3
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
RUNNER = ROOT / 'ci/driver-tests.py'


def run_runner(files, *extra_args):
    with tempfile.TemporaryDirectory(prefix='openwiz-ci2-proof-') as temporary:
        root = Path(temporary)
        for path, text in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding='utf-8')
        return subprocess.run(
            [sys.executable, '-I', str(RUNNER), '--root', str(root), *extra_args],
            capture_output=True, text=True, timeout=60,
        )


def barrier_script(name, peers, state_dir):
    return f"""import pathlib, sys, time
state = pathlib.Path({str(state_dir)!r})
(state / '{name}.ready').write_text('ready', encoding='utf-8')
deadline = time.monotonic() + 2.5
while time.monotonic() < deadline:
    if all((state / (p + '.ready')).exists() for p in {peers!r}):
        print('ok {name} line1', flush=True)
        print('ok {name} line2', flush=True)
        sys.exit(0)
    time.sleep(0.01)
print('serial-timeout {name}', file=sys.stderr, flush=True)
sys.exit(1)
"""


def bounded_script(name, state_dir):
    return f"""import fcntl, pathlib, sys, time
state = pathlib.Path({str(state_dir)!r})
lock_path = state / 'lock'
active_file = state / 'active'
peak_file = state / 'peak'

def update(delta):
    with lock_path.open('a+') as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        cur = int(active_file.read_text()) if active_file.exists() else 0
        cur += delta
        active_file.write_text(str(cur))
        peak = int(peak_file.read_text()) if peak_file.exists() else 0
        if cur > peak:
            peak_file.write_text(str(cur))
        return cur

cur = update(1)
try:
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        if peak_file.exists() and int(peak_file.read_text()) >= 2:
            break
        time.sleep(0.01)
    time.sleep(0.15)
    print('bounded {name}', flush=True)
finally:
    update(-1)
"""


class ParallelDriverTests(unittest.TestCase):
    def test_independent_drivers_run_in_parallel_by_default(self):
        with tempfile.TemporaryDirectory(prefix='openwiz-ci2-barrier-') as state:
            peers = ['alpha', 'beta', 'gamma']
            files = {}
            for name in peers:
                files[f'adapters/{name}/driver'] = ''
                files[f'adapters/{name}/test_driver.py'] = barrier_script(name, peers, state)
            result = run_runner(files)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stderr, '')
            self.assertEqual(result.stdout.splitlines(), [
                '== adapters/alpha/test_driver.py', 'ok alpha line1', 'ok alpha line2',
                '== adapters/beta/test_driver.py', 'ok beta line1', 'ok beta line2',
                '== adapters/gamma/test_driver.py', 'ok gamma line1', 'ok gamma line2',
                'driver-tests: ok (3 test files)',
            ])

    def test_worker_pool_is_bounded_by_jobs(self):
        with tempfile.TemporaryDirectory(prefix='openwiz-ci2-bound-') as state:
            names = ['d1', 'd2', 'd3', 'd4']
            files = {}
            for name in names:
                files[f'adapters/{name}/driver'] = ''
                files[f'adapters/{name}/test_driver.py'] = bounded_script(name, state)
            result = run_runner(files, '--jobs', '2')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            peak = int((Path(state) / 'peak').read_text())
            self.assertEqual(peak, 2, f'expected exact peak concurrency 2, got {peak}')
            self.assertEqual(result.stdout.splitlines()[-1], 'driver-tests: ok (4 test files)')

    def test_out_of_order_completion_keeps_readable_sorted_output_and_exit_code(self):
        with tempfile.TemporaryDirectory(prefix='openwiz-ci2-order-') as state:
            alpha = f"""import pathlib, sys, time
state = pathlib.Path({state!r})
deadline = time.monotonic() + 2.5
while time.monotonic() < deadline and not (state / 'gamma.done').exists():
    time.sleep(0.01)
for i in range(3):
    print(f'alpha-{{i}}', flush=True)
"""
            beta = """import sys
print('beta-out', flush=True)
print('beta-err', file=sys.stderr, flush=True)
sys.exit(3)
"""
            gamma = f"""import pathlib
state = pathlib.Path({state!r})
print('gamma-0', flush=True)
print('gamma-1', flush=True)
(state / 'gamma.done').write_text('done', encoding='utf-8')
"""
            files = {
                'adapters/alpha/driver': '', 'adapters/alpha/test_driver.py': alpha,
                'adapters/beta/driver': '', 'adapters/beta/test_driver.py': beta,
                'adapters/gamma/driver': '', 'adapters/gamma/test_driver.py': gamma,
            }
            result = run_runner(files, '--jobs', '3')
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout.splitlines(), [
                '== adapters/alpha/test_driver.py', 'alpha-0', 'alpha-1', 'alpha-2',
                '== adapters/beta/test_driver.py', 'beta-out',
                '== adapters/gamma/test_driver.py', 'gamma-0', 'gamma-1',
            ])
            self.assertEqual(result.stderr.splitlines(), [
                'beta-err',
                'driver-tests: failed: adapters/beta/test_driver.py',
            ])

    def test_invalid_jobs_refuses_before_running_tests(self):
        marker_script = 'import sys; print("SHOULD_NOT_RUN"); sys.exit(0)\n'
        files = {'adapters/abc/driver': '', 'adapters/abc/test_driver.py': marker_script}
        for bad in ('0', '-1', 'abc'):
            with self.subTest(jobs=bad):
                result = run_runner(files, '--jobs', bad)
                self.assertEqual(result.returncode, 2)
                self.assertIn('positive integer', result.stderr)
                self.assertNotIn('SHOULD_NOT_RUN', result.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
