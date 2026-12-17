#!/usr/bin/env python3
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
INSTALL = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('test_install', INSTALL / 'test_install.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

NAMES = ('grill', 'handoff', 'launch-fleet', 'research', 'setup', 'to-spec', 'to-tickets', 'triage')
CLASHES = ('handoff', 'research', 'to-spec', 'to-tickets', 'triage')


def skill(name, text):
    return b'---\nname: %s\n---\n%s\n' % (name.encode(), text.encode())


def bundled():
    files = {f'runtime/skills/{name}/SKILL.md': skill(name, 'Synthetic bundled copy.') for name in NAMES}
    files['runtime/skills/launch-fleet/scripts/fleet.sh'] = b'#!/bin/sh\necho synthetic bundled fleet\n'
    return files


class Skills(base.Bundles):
    def setUp(self):
        super().setUp()
        self.run_install(self.bundle(override=bundled()))
        self.home = self.base / 'home'
        self.home.mkdir()

    def skills(self, env=None):
        result = subprocess.run([sys.executable, '-I', str(INSTALL / 'install'), 'skills', '--root', str(self.root)],
                                capture_output=True, text=True,
                                env={'PATH': os.environ['PATH'], 'HOME': str(self.home), **(env or {})})
        return result.returncode, json.loads(result.stdout or '{}')

    def text(self, folder, name='grill'):
        return (folder / name / 'SKILL.md').read_bytes()

    def rows(self, result):
        return {row['id']: row for row in result.get('harnesses', [])}


class Report(Skills):
    def test_no_agent_folder_is_absent_and_never_reported_installed(self):
        code, result = self.skills()
        self.assertEqual((code, result.get('outcome')), (5, 'refused'), result)
        for row in result['harnesses']:
            with self.subTest(agent=row['id']):
                self.assertEqual(row['state'], 'absent')
                folder = str(self.home / ('.config/opencode' if row['id'] == 'opencode' else
                                          '.claude' if row['id'] == 'claude-code' else '.' + row['id']))
                self.assertIn(folder, row['next'])
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [])
        self.assertFalse((self.root / 'skills').exists())

    def test_codex_home_lands_the_skills_there_and_leaves_dot_codex_alone(self):
        elsewhere = self.base / 'codex-elsewhere'
        elsewhere.mkdir()
        code, result = self.skills(env={'CODEX_HOME': str(elsewhere)})
        self.assertEqual((code, result.get('outcome')), (0, 'installed'), result)
        row = self.rows(result)['codex']
        self.assertEqual((row['state'], row['path']), ('installed', str(elsewhere / 'skills')))
        self.assertEqual(sorted(p.name for p in (elsewhere / 'skills').iterdir()), sorted(NAMES))
        self.assertFalse((self.home / '.codex').exists())


class PerSkill(Skills):
    def test_the_users_own_same_named_skills_in_one_agent_block_nothing_else(self):
        (self.home / '.claude').mkdir()
        own = self.home / '.codex/skills'
        for name in CLASHES:
            (own / name).mkdir(parents=True)
            (own / name / 'SKILL.md').write_bytes(b'The owner ' + name.encode() + b'.\n')
        before = base.snapshot(own)
        code, result = self.skills()
        self.assertEqual((code, result.get('outcome')), (0, 'partial'), result)
        rows = self.rows(result)
        self.assertEqual(rows['claude-code']['state'], 'installed')
        self.assertEqual(sorted(p.name for p in (self.home / '.claude/skills').iterdir()), sorted(NAMES))
        self.assertEqual(rows['codex']['state'], 'partial')
        self.assertEqual([s['skill'] for s in rows['codex']['skipped']], list(CLASHES))
        for skipped in rows['codex']['skipped']:
            with self.subTest(skill=skipped['skill']):
                self.assertIn(str(own / skipped['skill']), skipped['next'])
                self.assertIn('Codex', skipped['next'])
                self.assertIn('run this again', skipped['next'])
        for name in set(NAMES) - set(CLASHES):
            self.assertEqual(self.text(own, name), skill(name, 'Synthetic bundled copy.'))
        self.assertEqual({k: v for k, v in base.snapshot(own).items() if k.split('/')[0] in CLASHES}, before)
        self.assertEqual(sorted(p.name for p in (self.root / 'skills').iterdir()), sorted(NAMES))
        again = self.skills()
        self.assertEqual((again[0], again[1].get('outcome')), (0, 'partial'))
        self.assertEqual({k: v for k, v in base.snapshot(own).items() if k.split('/')[0] in CLASHES}, before)

    def test_a_linked_skill_folder_is_skipped_and_its_link_kept(self):
        (self.home / '.claude/skills').mkdir(parents=True)
        mine = self.base / 'my-grill'
        mine.mkdir()
        os.symlink(mine, self.home / '.claude/skills/grill')
        code, result = self.skills()
        self.assertEqual((code, result.get('outcome')), (0, 'partial'), result)
        skipped = self.rows(result)['claude-code']['skipped']
        self.assertEqual([s['skill'] for s in skipped], ['grill'])
        self.assertIn(str(self.home / '.claude/skills/grill'), skipped[0]['next'])
        self.assertNotIn('nothing was changed', skipped[0]['next'])
        self.assertEqual(os.readlink(self.home / '.claude/skills/grill'), str(mine))
        self.assertEqual(list(mine.iterdir()), [])

    def test_a_kept_folder_beside_skills_is_counted_apart_from_skills(self):
        own = self.home / '.claude/.claude-plugin'
        own.mkdir(parents=True)
        (own / 'plugin.json').write_bytes(b'{"name":"mine"}\n')
        kept = self.home / '.claude/skills/grill'
        kept.mkdir(parents=True)
        (kept / 'SKILL.md').write_bytes(b'The owner grill.\n')
        code, result = self.skills()
        self.assertEqual((code, result.get('outcome')), (0, 'partial'), result)
        row = self.rows(result)['claude-code']
        self.assertEqual([item['skill'] for item in row['skipped']], ['grill', '.claude-plugin'])
        folder = next(item for item in row['skipped'] if item['skill'] == '.claude-plugin')
        self.assertIn(f'{own} is your own folder, not OpenWiz\'s copy', folder['next'])
        self.assertNotIn('.claude-plugin skill', folder['next'])
        self.assertIn('did not get 1 skill(s)', row['next'])
        self.assertIn('kept 1 folder(s)', row['next'])
        self.assertNotIn('did not get 2 skill', row['next'])
        self.assertEqual((own / 'plugin.json').read_bytes(), b'{"name":"mine"}\n')
        self.assertEqual((kept / 'SKILL.md').read_bytes(), b'The owner grill.\n')
        self.assertTrue((self.home / '.claude/skills/handoff/SKILL.md').is_file())

    def test_a_marked_copy_names_extra_files_before_it_is_replaced(self):
        files = bundled()
        files['runtime/contracts/install.v1.md'] = b'Synthetic contract.\n'
        manifest, archive, _ = self.bundle(override=files)
        root, home = self.base / 'contracts-root', self.base / 'contracts-home'
        (home / '.claude').mkdir(parents=True)
        installed = subprocess.run([sys.executable, '-I', str(INSTALL / 'install.py'), '--manifest', str(manifest),
                                    '--archive', str(archive), '--manifest-sha256',
                                    base.sha(manifest.read_bytes()), '--root', str(root), '--target', base.TARGETS[2]],
                                   capture_output=True, text=True)
        self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)

        def skills():
            result = subprocess.run([sys.executable, '-I', str(INSTALL / 'install'), 'skills', '--root', str(root)],
                                    capture_output=True, text=True,
                                    env={'PATH': os.environ['PATH'], 'HOME': str(home)})
            return result.returncode, json.loads(result.stdout or '{}')

        code, result = skills()
        self.assertEqual(code, 0, result)
        copied = home / '.claude/contracts/install.v1.md'
        self.assertEqual(copied.read_bytes(), b'Synthetic contract.\n')
        extra = home / '.claude/contracts/notes.md'
        extra.write_bytes(b'Synthetic owner note.\n')
        code, result = skills()
        self.assertEqual(code, 0, result)
        row = self.rows(result)['claude-code']
        self.assertIn('notes.md', row['next'])
        self.assertIn('replaced whole', row['next'])
        self.assertFalse(extra.exists())
        self.assertEqual(copied.read_bytes(), b'Synthetic contract.\n')



class Truthful(Skills):
    def test_a_linked_canonical_folder_is_refused_on_its_own_and_every_agent_still_installs(self):
        (self.home / '.claude').mkdir()
        dotfiles = self.base / 'dotfiles-skills'
        dotfiles.mkdir()
        os.symlink(dotfiles, self.root / 'skills')
        code, result = self.skills()
        self.assertEqual((code, result.get('outcome')), (0, 'partial'), result)
        self.assertEqual(self.rows(result)['claude-code']['state'], 'installed')
        self.assertEqual(sorted(p.name for p in (self.home / '.claude/skills').iterdir()), sorted(NAMES))
        self.assertIn(str(self.root / 'skills'), result.get('canonical_refused', ''))
        self.assertEqual(list(dotfiles.iterdir()), [])
        self.assertTrue((self.root / 'skills').is_symlink())

    @unittest.skipIf(os.getuid() == 0, 'root ignores write permission')
    def test_a_read_only_agent_folder_fails_on_its_own_row_and_the_next_agent_installs(self):
        (self.home / '.claude/skills').mkdir(parents=True)
        (self.home / '.claude/skills').chmod(0o500)
        self.addCleanup((self.home / '.claude/skills').chmod, 0o700)
        (self.home / '.codex').mkdir()
        code, result = self.skills()
        self.assertEqual((code, result.get('outcome')), (0, 'partial'), result)
        rows = self.rows(result)
        self.assertEqual(rows['claude-code']['state'], 'refused')
        self.assertIn(str(self.home / '.claude/skills'), rows['claude-code']['next'])
        self.assertIn('run this again', rows['claude-code']['next'])
        self.assertEqual(list((self.home / '.claude/skills').iterdir()), [])
        self.assertEqual(rows['codex']['state'], 'installed')
        self.assertEqual(sorted(p.name for p in (self.home / '.codex/skills').iterdir()), sorted(NAMES))
        self.assertEqual(sorted(p.name for p in (self.root / 'skills').iterdir()), sorted(NAMES))

    @unittest.skipIf(os.getuid() == 0, 'root ignores write permission')
    def test_when_no_agent_can_be_written_the_canonical_folder_is_not_written_either(self):
        (self.home / '.claude/skills').mkdir(parents=True)
        (self.home / '.claude/skills').chmod(0o500)
        self.addCleanup((self.home / '.claude/skills').chmod, 0o700)
        code, result = self.skills()
        self.assertEqual((code, result.get('outcome')), (5, 'refused'), result)
        self.assertEqual(self.rows(result).get('claude-code', {}).get('state'), 'refused')
        self.assertFalse((self.root / 'skills').exists())



class Isolation(base.Bundles):
    def test_the_in_process_installer_suites_never_touch_an_agent_home_outside_their_synthetic_home(self):
        codex = self.base / 'developer-codex'
        (codex / 'skills/grill').mkdir(parents=True)
        (codex / 'skills/grill/.openwiz-skill').write_bytes(b'openwiz.skill-copy.v1\n' + b'2' * 40 + b'\n')
        (codex / 'skills/grill/SKILL.md').write_bytes(b'The developer sentinel.\n')
        home = self.base / 'developer-home'
        home.mkdir()
        before = base.snapshot(self.base)
        suites = ('installer/test_root_safety.py', 'installer/test_installer.py')
        env = {'PATH': os.environ['PATH'], 'HOME': str(home), 'CODEX_HOME': str(codex), 'TMPDIR': str(self.base / 'tmp')}
        bootstrap = ("import os, runpy, sys; os.fsync = lambda fd: None; "
                     "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        procs = [(suite, subprocess.Popen([sys.executable, '-I', '-c', bootstrap, str(INSTALL / 'tests' / suite)],
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env))
                 for suite in suites]
        for suite, proc in procs:
            with self.subTest(suite=suite):
                _, stderr = proc.communicate()
                self.assertEqual(proc.returncode, 0, stderr[-2000:])
        self.assertEqual({k: v for k, v in base.snapshot(self.base).items() if not k.startswith('tmp')}, before)


if __name__ == '__main__':
    unittest.main()
