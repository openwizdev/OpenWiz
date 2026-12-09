#!/usr/bin/env python3
from concurrent.futures import ThreadPoolExecutor, as_completed
import contextlib
import hashlib
import io
import json
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE / 'fixtures'))
sys.dont_write_bytecode = True
import release

RUNNER = HERE / 'rehearse.py'
SKILLS = ROOT / '.wizskills/skills'
SOURCE = '1' * 40
TARGET = {('Linux', 'x86_64'): 'x86_64-unknown-linux-gnu', ('Linux', 'aarch64'): 'aarch64-unknown-linux-gnu',
          ('Darwin', 'arm64'): 'aarch64-apple-darwin',
          ('Darwin', 'x86_64'): 'x86_64-apple-darwin'}.get((platform.system(), platform.machine()))
STEPS = ['preflight', 'install', 'build_identity', 'setup', 'skills', 'first_fleet_dry_run']
BREAKS = {
    'flipped-archive-byte': ('install', 'refused'),
    'other-version-manifest': ('install', "it installed version '0.0.98'"),
    'other-commit-identity': ('build_identity', "the build identity reads source '%s'" % ('2' * 40)),
    'setup-needs-cloudroom': ('setup', "the setup check reads cloudroom 'cloudroom_missing'"),
    'dry-run-writes': ('first_fleet_dry_run', 'it wrote to GitHub'),
    'calls-cargo': ('build_identity', 'it called a build tool or the harness: cargo build --release'),
}
sys.path.insert(0, str(HERE))
import rehearse


def caller_env():
    return {k: v for k, v in os.environ.items() if not rehearse.SECRET.fullmatch(k)}


@unittest.skipUnless(TARGET, 'only on a machine the installer supports')
class Rehearse(unittest.TestCase):
    def setUp(self):
        self.assertTrue((SKILLS / 'install/SKILL.md').is_file(), 'run tools/wizskills/install.py first')
        self.work = Path(tempfile.mkdtemp(prefix='rehearse-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)

    def rehearse(self, planted=None, env=None):
        skills = self.work / 'skills'
        shutil.copytree(SKILLS, skills, symlinks=False)
        if planted == 'dry-run-writes':
            release.plant_skill(skills)
        archive = release.build(self.work / 'run', skills, source=SOURCE, target=TARGET, planted=planted)
        output = self.work / 'rehearsal.json'
        done = subprocess.run([sys.executable, '-I', str(RUNNER), '--assets', str(archive.parent),
                               '--target', TARGET, '--version', '0.0.99', '--source', SOURCE,
                               '--checkout', str(ROOT), '--skills', str(skills), '--output', str(output)],
                              capture_output=True, text=True, env=caller_env() if env is None else env, timeout=600)
        receipt = json.loads(output.read_text()) if output.exists() else None
        return done, receipt, archive

    def test_good_package_passes_every_step(self):
        done, receipt, archive = self.rehearse()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(receipt, {
            'schema': 'openwiz.rehearsal.v1', 'version': '0.0.99', 'source': SOURCE, 'target': TARGET,
            'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
            'manifest_sha256': hashlib.sha256(
                (archive.parent / ('openwiz-%s.manifest.json' % TARGET)).read_bytes()).hexdigest(),
            'status': 'pass', 'steps': [{'name': name, 'status': 'pass'} for name in STEPS]})
        self.assertEqual(done.stdout.splitlines(), ['step %s: pass' % name for name in STEPS] + ['rehearsal: pass'])

    def _assert_planted_break(self, planted):
        step, words = BREAKS[planted]
        done, receipt, _ = self.rehearse(planted)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        at = STEPS.index(step)
        self.assertEqual(receipt['status'], 'fail')
        self.assertEqual(receipt['steps'], [{'name': n, 'status': 'pass'} for n in STEPS[:at]]
                         + [{'name': step, 'status': 'fail'}])
        self.assertIn('step %s: fail: ' % step, done.stdout)
        self.assertIn(words, done.stdout)
        self.assertTrue(done.stdout.endswith('rehearsal: fail\n'), done.stdout)

    def test_each_planted_break_fails_its_named_step(self):
        only = os.environ.get('REHEARSE_PLANTED')
        targets = [only] if only else list(BREAKS)
        for planted in targets:
            with self.subTest(planted=planted):
                if only is None:
                    self.setUp()
                self._assert_planted_break(planted)

    def test_a_token_in_the_environment_is_refused(self):
        done, receipt, _ = self.rehearse(env=dict(caller_env(), GH_TOKEN='synthetic-not-a-token'))
        self.assertEqual(done.returncode, 2)
        self.assertIsNone(receipt)
        self.assertIn('GH_TOKEN', done.stderr)


    def test_an_agent_cli_on_the_strangers_path_is_refused(self):
        tools = self.work / 'callers-bin'
        tools.mkdir()
        (tools / 'boat').write_text('#!/bin/sh\nexit 0\n')
        (tools / 'boat').chmod(0o755)
        skills = self.work / 'skills'
        shutil.copytree(SKILLS, skills, symlinks=False)
        archive = release.build(self.work / 'run', skills, source=SOURCE, target=TARGET)
        output = self.work / 'rehearsal.json'
        err = io.StringIO()
        with mock.patch.object(rehearse, 'ALLOWED', rehearse.ALLOWED + ('boat',)), \
                mock.patch.dict(os.environ, dict(caller_env(), PATH=str(tools) + os.pathsep + os.environ.get('PATH', '')),
                                clear=True), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = rehearse.main(['--assets', str(archive.parent), '--target', TARGET, '--version', '0.0.99',
                                  '--source', SOURCE, '--checkout', str(ROOT), '--skills', str(skills),
                                  '--output', str(output)])
        self.assertEqual(code, 2, err.getvalue())
        self.assertFalse(output.exists())
        self.assertIn("boat is on the stranger's PATH", err.getvalue())


class ParallelRunner(unittest.TestCase):
    def test_parallel_runner_covers_every_test_and_break_once_and_fails_closed(self):
        discover, runner_fn = globals().get('discover_tasks'), globals().get('run_parallel')
        self.assertIsNotNone(discover)
        self.assertIsNotNone(runner_fn)
        planned, expected = discover(), []
        def walk(item):
            if isinstance(item, unittest.TestSuite):
                for sub in item:
                    walk(sub)
            else:
                tid = item.id().removeprefix(f'{item.__module__}.')
                expected.extend([(tid, p) for p in BREAKS] if tid == 'Rehearse.test_each_planted_break_fails_its_named_step' else [(tid, None)])
        walk(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
        self.assertEqual((len(planned), set(planned)), (len(set(planned)), set(expected)))
        ok_err, sample, seen = 'Ran 1 test in 0.001s\n\nOK\n', [('a', None), ('b', 'x'), ('b', 'y')], []
        def ok_runner(task):
            seen.append(task)
            return subprocess.CompletedProcess([task[0]], 0, '', ok_err)
        self.assertEqual(runner_fn(sample, ok_runner, 2, io.StringIO(), io.StringIO()), 0)
        self.assertEqual(set(seen), set(sample))
        for bad in (
            lambda t: subprocess.CompletedProcess([t[0]], 1 if t == ('b', 'x') else 0, '', 'FAILED\n' if t == ('b', 'x') else ok_err),
            lambda t: (_ for _ in ()).throw(subprocess.TimeoutExpired([t[0]], 1)) if t == ('b', 'x') else subprocess.CompletedProcess([t[0]], 0, '', ok_err),
            lambda t: subprocess.CompletedProcess([t[0]], 0, '', '' if t == ('b', 'x') else ok_err),
        ):
            self.assertNotEqual(runner_fn(sample, bad, 2, io.StringIO(), io.StringIO()), 0)


def _worker_count(total):
    detected = os.cpu_count() or 1
    try:
        with open('/sys/fs/cgroup/cpu.max') as f:
            quota, period = f.read().split()[:2]
        if quota != 'max' and int(period) > 0:
            detected = min(detected, max(1, int(quota) // int(period)))
    except (OSError, ValueError):
        pass
    return max(1, min(4, detected, total))


def discover_tasks(module=None):
    suite = unittest.defaultTestLoader.loadTestsFromModule(module or sys.modules[__name__])
    tasks = []
    def collect(item):
        if isinstance(item, unittest.TestSuite):
            for sub in item:
                collect(sub)
        else:
            tid = item.id().removeprefix(f'{item.__module__}.')
            if tid == 'Rehearse.test_each_planted_break_fails_its_named_step':
                tasks.extend((tid, planted) for planted in BREAKS)
            else:
                tasks.append((tid, None))
    collect(suite)
    return [t for t in tasks if t[1] is not None or 'good_package' in t[0]] + [
        t for t in tasks if t[1] is None and 'good_package' not in t[0]]


def run_parallel(tasks=None, runner=None, workers=None, out=None, err=None):
    ordered = list(discover_tasks() if tasks is None else tasks)
    if not ordered:
        return 1
    count = _worker_count(len(ordered)) if workers is None else max(1, min(int(workers), len(ordered)))
    stdout = sys.stdout if out is None else out
    stderr = sys.stderr if err is None else err
    def default_runner(task):
        tid, planted = task
        env = dict(os.environ, REHEARSE_SERIAL='1')
        if planted is None:
            env.pop('REHEARSE_PLANTED', None)
        else:
            env['REHEARSE_PLANTED'] = planted
        return subprocess.run(
            [sys.executable, '-I', __file__, '-v', tid], env=env, capture_output=True, text=True, timeout=600)
    run_one = runner or default_runner
    failed, seen = 0, set()
    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = {pool.submit(run_one, task): task for task in ordered}
        for fut in as_completed(futures):
            task = futures[fut]
            try:
                proc = fut.result()
            except Exception as exc:
                stderr.write(f'{task}: worker failed: {exc}\n')
                failed = failed or 1
                continue
            seen.add(task)
            if proc.stdout:
                stdout.write(proc.stdout)
            if proc.stderr:
                stderr.write(proc.stderr)
            ok_output = bool(re.search(r'^Ran 1 test in ', proc.stderr, re.M)
                             and re.search(r'^OK(?:\s|\Z)', proc.stderr, re.M))
            if proc.returncode != 0 or not ok_output:
                failed = proc.returncode or 1
    if seen != set(ordered):
        failed = failed or 1
    return failed


if __name__ == '__main__':
    if len(sys.argv) == 1 and os.environ.get('REHEARSE_SERIAL') != '1':
        sys.exit(run_parallel())
    unittest.main()
