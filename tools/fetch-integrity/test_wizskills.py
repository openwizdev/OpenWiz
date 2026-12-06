#!/usr/bin/env python3
import json
from pathlib import Path
from shlex import quote
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'wizskills'))
from test_install import Fixture, git, snapshot

REFUSAL = 'fetch integrity refused: WizSkills install: install.sh'


class WizSkillsIntegrity(Fixture):
    def setUp(self):
        super().setUp()
        self.marker = self.tmp / 'run-marker'
        self.mark_run = f"printf 'ran\\n' > {quote(str(self.marker))}"

    def tag(self, source, pin, record_tree):
        name = 'v' + pin['version']
        record = dict(pin, schema='openwiz.wizskills.release.v1', tree=record_tree)
        git('tag', '-a', name, '-m', json.dumps(record), pin['commit'], cwd=source, env=self.env)
        git('push', '-q', str(self.remote), f'refs/tags/{name}', cwd=source, env=self.env)

    def assert_integrity_refusal(self, pin):
        self.lock(pin)
        before = snapshot(self.dest)
        result = self.install()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(self.marker.exists())
        self.assertEqual(snapshot(self.dest), before)
        self.assertIn(REFUSAL, result.stderr.splitlines())

    def test_checked_release_reaches_the_installer(self):
        pin = self.release('0.1.0', before_fetch=self.mark_run)
        self.installed(pin)
        self.assertEqual(self.marker.read_bytes(), b'ran\n')
        self.assertEqual(git('rev-parse', 'HEAD^{tree}', cwd=self.dest, env=self.env), pin['tree'])

    def test_changed_installer_tree_is_refused_before_execution(self):
        original = self.release('0.1.0', before_fetch=self.mark_run)
        source = self.tmp / 'src-0.1.0'
        installer = source / 'install.sh'
        installer.write_bytes(installer.read_bytes() + b'\n')
        git('commit', '-qam', 'Change one byte in the synthetic installer', cwd=source, env=self.env)
        commit = git('rev-parse', 'HEAD', cwd=source, env=self.env)
        self.assertNotEqual(git('rev-parse', 'HEAD^{tree}', cwd=source, env=self.env), original['tree'])
        pin = dict(original, version='0.1.1', commit=commit)
        self.tag(source, pin, pin['tree'])
        self.assert_integrity_refusal(pin)

    def test_mismatched_release_record_is_refused_before_execution(self):
        original = self.release('0.1.0', before_fetch=self.mark_run)
        pin = dict(original, version='0.1.1')
        self.tag(self.tmp / 'src-0.1.0', pin, '0' * 40)
        self.assert_integrity_refusal(pin)

    def test_pin_mismatch_preserves_the_previously_installed_release(self):
        previous = self.release('0.1.0', before_fetch=self.mark_run)
        self.installed(previous)
        self.marker.unlink()
        selected = self.release('0.1.1', before_fetch=self.mark_run)
        self.assert_integrity_refusal(selected)


if __name__ == '__main__':
    unittest.main()
