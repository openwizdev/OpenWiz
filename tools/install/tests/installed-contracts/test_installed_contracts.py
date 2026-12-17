#!/usr/bin/env python3
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
INSTALL = ROOT / 'tools/install'
sys.path.insert(0, str(ROOT / 'tools/release'))
from test_product_identity import build, collector

TARGET = 'x86_64-unknown-linux-gnu'
VERSION = '0.0.99'
HARNESS_HOMES = ('.claude', '.codex', '.cursor', '.config/opencode', '.grok')
OLD_SPEC_WITHOUT_CHECKPOINTS = json.dumps({'body': '# Spec\n\nNo checkpoints.\n', 'createdAt': '2026-01-01T00:00:00Z'})
CONTRACTS_READ_FROM_ABOVE_SKILLS = (('to-tickets/scripts/check-approval.sh', 'contracts/checkpoints.v1.md'),
                                    ('launch-fleet/scripts/merge.py', 'contracts/checkpoints.v1.md'),
                                    ('launch-fleet/scripts/effects.py', 'contracts/ops-dispatch.v1.schema.json'),
                                    ('write-driver/scripts/write_driver.py', 'contracts/write-driver.v1.md'))


def _fast_tmp_dir(min_bytes=64 * 1024 * 1024):
    if sys.platform != 'linux' or not os.path.isdir('/dev/shm') or not os.access('/dev/shm', os.W_OK | os.X_OK):
        return None
    try:
        return '/dev/shm' if shutil.disk_usage('/dev/shm').free >= min_bytes else None
    except OSError:
        return None


def _worker_count(task_count):
    if task_count <= 0:
        return 1
    detected = os.cpu_count() or 1
    try:
        parts = Path('/sys/fs/cgroup/cpu.max').read_text(encoding='utf-8').split()
        if len(parts) >= 2 and parts[0] != 'max':
            quota, period = int(parts[0]), int(parts[1])
            if quota > 0 and period > 0:
                detected = min(detected, max(1, quota // period))
    except (OSError, ValueError):
        pass
    return max(1, min(detected, 8, task_count))


def run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


class InstalledContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (ROOT / '.wizskills/skills').is_dir():
            raise AssertionError('Install WizSkills first: python3 -I tools/wizskills/install.py')
        cls.tmp = tempfile.TemporaryDirectory(prefix='openwiz-installed-contracts-', dir=_fast_tmp_dir())
        work = Path(cls.tmp.name)
        source = run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], check=True).stdout.strip()
        binaries, job = work / 'bin', work / 'job'
        binaries.mkdir()
        job.mkdir()
        receipts = build(binaries, source, TARGET, job, VERSION)
        products = work / 'products'
        result = run(collector(ROOT, binaries, products, source, TARGET, receipts, VERSION))
        assert result.returncode == 0, 'build_products refused: ' + result.stderr
        package = work / 'package'
        import package as release_package
        real_gzip = gzip.GzipFile

        def fast_gzip(*args, **kwargs):
            kwargs.setdefault('compresslevel', 1)
            return real_gzip(*args, **kwargs)

        with mock.patch.object(release_package.gzip, 'GzipFile', fast_gzip):
            release_package.assemble(products, Path(str(products) + '.json'), package)
        manifest = package / f'openwiz-{VERSION}-{TARGET}.manifest.json'
        digest = (package / f'openwiz-{TARGET}.sha256').read_text().split()[0]
        cls.root, cls.home = work / 'installed', work / 'home'
        result = run([sys.executable, '-I', str(INSTALL / 'install.py'), '--manifest', str(manifest),
                      '--archive', str(package / f'openwiz-{VERSION}-{TARGET}.tar.gz'),
                      '--manifest-sha256', digest, '--root', str(cls.root), '--target', TARGET])
        assert result.returncode == 0, 'install refused: ' + result.stdout + result.stderr
        for folder in HARNESS_HOMES:
            (cls.home / folder).mkdir(parents=True)
        result = run([sys.executable, '-I', str(INSTALL / 'install'), 'skills', '--root', str(cls.root)],
                     env={'PATH': os.environ['PATH'], 'HOME': str(cls.home)})
        cls.skills = json.loads(result.stdout or '{}')
        assert result.returncode == 0, 'install skills refused: ' + result.stdout + result.stderr
        cls.defaults = {base: sorted(p.parent.name for p in (base / 'skills').glob('*/SKILL.md'))
                        for base in [cls.root, *(cls.home / folder for folder in HARNESS_HOMES)]}
        result = run([sys.executable, '-I', str(INSTALL / 'install'), 'skills', '--root', str(cls.root), '--all'],
                     env={'PATH': os.environ['PATH'], 'HOME': str(cls.home)})
        assert result.returncode == 0, 'install skills --all refused: ' + result.stdout + result.stderr
        cls.all_skills = json.loads(result.stdout)
        cls.path_without_gh = work / 'nogh'
        cls.path_without_gh.mkdir()
        for tool in ('sh', 'python3', 'git', 'jq'):
            found = next((Path(d) / tool for d in os.environ['PATH'].split(':') if (Path(d) / tool).is_file()), None)
            if found:
                (cls.path_without_gh / tool).symlink_to(found)
        cls.bases = [cls.root, cls.root / 'current/runtime'] + [cls.home / f for f in HARNESS_HOMES]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_skills_install_reports_every_agent_installed(self):
        self.assertEqual(self.skills.get('outcome'), 'installed', self.skills)
        core = json.loads((self.root / 'current/runtime/skills/install/core.json').read_text())['skills']
        self.assertCountEqual(self.skills['skills'], core)
        self.assertIn('wiz', core)
        for base, names in self.defaults.items():
            with self.subTest(installed=str(base)):
                self.assertCountEqual(names, core)
        self.assertEqual(self.all_skills['outcome'], 'installed', self.all_skills)

    def test_the_installed_plan_checker_reads_its_contract_from_every_install(self):
        def check_base(base):
            checker = base / 'skills/to-tickets/scripts/check-approval.sh'
            if not checker.is_file():
                return checker, None
            return checker, run(['sh', str(checker), '--checkpoints', '7'], input=OLD_SPEC_WITHOUT_CHECKPOINTS,
                                env={'PATH': os.environ['PATH'], 'HOME': str(self.home)})

        with ThreadPoolExecutor(max_workers=_worker_count(len(self.bases))) as pool:
            results = list(pool.map(check_base, self.bases))
        for base, (checker, result) in zip(self.bases, results):
            with self.subTest(installed=str(base)):
                self.assertIsNotNone(result, checker)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('#7 checkpoint answers are valid', result.stdout)

    def test_every_contract_an_installed_script_reads_is_installed_beside_it(self):
        for base in self.bases:
            for script, contract in CONTRACTS_READ_FROM_ABOVE_SKILLS:
                with self.subTest(installed=str(base), script=script):
                    self.assertTrue((base / 'skills' / script).is_file(), base / 'skills' / script)
                    self.assertTrue((base / contract).is_file(), base / contract)

    def test_the_installed_status_note_accepts_the_skills_it_was_given(self):
        version = next(line.removeprefix('  version: ') for line in
                       (self.root / 'skills/launch-fleet/SKILL.md').read_text().splitlines()
                       if line.startswith('  version: '))
        targets = self.bases[:1] + self.bases[2:]

        def check_status(base):
            return run([sys.executable, '-I', str(base / 'skills/launch-fleet/scripts/status.py'), 'write',
                        '--repo', 'synthetic/repo', '--ticket', '7', '--agent', 'builder',
                        '--harness', 'claude-code', '--model', 'synthetic', '--state', 'working',
                        '--skills', 'launch-fleet@' + version, '--step', 'Testing the install.'],
                       env={'PATH': str(self.path_without_gh), 'HOME': str(self.home)})

        with ThreadPoolExecutor(max_workers=_worker_count(len(targets))) as pool:
            results = list(pool.map(check_status, targets))
        for base, result in zip(targets, results):
            with self.subTest(installed=str(base)):
                self.assertNotIn('refused', result.stderr)
                self.assertIn('docs/agents/fleet.md', result.stderr)

    def test_every_installed_python_script_imports_cleanly(self):
        probe = (
            'import importlib.util, pathlib, sys\n'
            'base = pathlib.Path(sys.argv[1])\n'
            'scripts = sorted(p for p in base.glob("skills/*/scripts/**/*.py") '
            'if "fixtures" not in p.parts and "evidence" not in p.parts '
            'and not p.name.startswith(("test_", "test-")))\n'
            'assert any(p.as_posix().endswith("skills/launch-fleet/scripts/post.py") for p in scripts)\n'
            'failures = []\n'
            'for i, p in enumerate(scripts):\n'
            '    parent = str(p.parent)\n'
            '    added = parent not in sys.path\n'
            '    if added:\n'
            '        sys.path.insert(0, parent)\n'
            '    try:\n'
            '        spec = importlib.util.spec_from_file_location(f"installed_script_{i}", p)\n'
            '        mod = importlib.util.module_from_spec(spec)\n'
            '        spec.loader.exec_module(mod)\n'
            '    except BaseException as exc:\n'
            '        failures.append(f"{p.relative_to(base)}: {type(exc).__name__}: {exc}")\n'
            '    finally:\n'
            '        if added and parent in sys.path:\n'
            '            sys.path.remove(parent)\n'
            'if failures:\n'
            '    sys.stderr.write("\\n".join(failures) + "\\n")\n'
            '    sys.exit(1)\n'
        )
        def check_imports(base):
            return run([sys.executable, '-I', '-c', probe, str(base)],
                       env={'PATH': str(self.path_without_gh), 'HOME': str(self.home)})

        with ThreadPoolExecutor(max_workers=_worker_count(len(self.bases))) as pool:
            results = list(pool.map(check_imports, self.bases))
        for base, result in zip(self.bases, results):
            with self.subTest(installed=str(base)):
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_remove_previews_the_contracts_copies(self):
        result = run([sys.executable, '-I', str(INSTALL / 'install'), 'remove', '--root', str(self.root)],
                     env={'PATH': os.environ['PATH'], 'HOME': str(self.home)})
        value = json.loads(result.stdout)
        self.assertIn(str(self.root / 'contracts'), value['delete'])
        self.assertIn(str(self.root / '.claude-plugin'), value['delete'])
        listed = {row['path']: row.get('beside') for row in value['skills']}
        for folder in HARNESS_HOMES:
            base = self.home / folder
            self.assertEqual(listed.get(str(base / 'skills')), [str(base / 'contracts'), str(base / '.claude-plugin')])


if __name__ == '__main__':
    unittest.main()
