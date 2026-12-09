#!/usr/bin/env python3
import contextlib
import hashlib
import io
import json
import os
import platform
from pathlib import Path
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

    def test_each_planted_break_fails_its_named_step(self):
        for planted, (step, words) in BREAKS.items():
            with self.subTest(planted=planted):
                self.setUp()
                done, receipt, _ = self.rehearse(planted)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                at = STEPS.index(step)
                self.assertEqual(receipt['status'], 'fail')
                self.assertEqual(receipt['steps'], [{'name': n, 'status': 'pass'} for n in STEPS[:at]]
                                 + [{'name': step, 'status': 'fail'}])
                self.assertIn('step %s: fail: ' % step, done.stdout)
                self.assertIn(words, done.stdout)
                self.assertTrue(done.stdout.endswith('rehearsal: fail\n'), done.stdout)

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
    def test_parallel_runner_executes_and_fails_closed(self):
        runner = globals().get('run_parallel')
        self.assertIsNotNone(runner, 'run_parallel must be defined')

        class Passing(unittest.TestCase):
            def test_one(self):
                self.assertEqual(1 + 1, 2)

            def test_two(self):
                self.assertTrue(True)

        class Broken(unittest.TestCase):
            def test_subtest_fail(self):
                with self.subTest('planted'):
                    self.fail('planted subtest failure')

            def test_boom(self):
                raise RuntimeError('planted boom')

        for workers in (2, 1):
            buf = io.StringIO()
            self.assertEqual(runner(unittest.defaultTestLoader.loadTestsFromTestCase(Passing), workers=workers, stream=buf), 0)
            self.assertIn('Ran 2 tests in', buf.getvalue())
            self.assertTrue(buf.getvalue().rstrip().endswith('OK'))
        bad = io.StringIO()
        self.assertEqual(runner(unittest.defaultTestLoader.loadTestsFromTestCase(Broken), workers=2, stream=bad), 1)
        self.assertIn('planted subtest failure', bad.getvalue())
        self.assertIn('planted boom', bad.getvalue())
        self.assertIn('FAILED (', bad.getvalue())
        if sys.platform == 'linux':
            probe = (
                'import importlib.util, io, os, sys, unittest\n'
                'spec = importlib.util.spec_from_file_location("mod", sys.argv[1])\n'
                'mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n'
                'class Crash(unittest.TestCase):\n'
                '    def test_a(self): os._exit(2)\n'
                '    def test_b(self): self.assertTrue(True)\n'
                'buf = io.StringIO()\n'
                'rc = mod.run_parallel(unittest.defaultTestLoader.loadTestsFromTestCase(Crash), workers=2, stream=buf)\n'
                'assert rc == 1 and "FAILED (" in buf.getvalue(), (rc, buf.getvalue())\n'
            )
            p = subprocess.run([sys.executable, '-I', '-c', probe, os.path.abspath(__file__)],
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == '__main__':
    unittest.main()
