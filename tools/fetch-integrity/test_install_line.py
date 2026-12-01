#!/usr/bin/env python3
from importlib.machinery import SourceFileLoader
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
INSTALL = Path(__file__).resolve().parents[1] / 'install'
sys.path.insert(0, str(INSTALL))
from test_install import Bundles, sha, snapshot

spec = importlib.util.spec_from_loader(
    'install_entry', SourceFileLoader('install_entry', str(INSTALL / 'install')))
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)

TARGET = 'x86_64-unknown-linux-gnu'
ASSET = f'openwiz-{TARGET}'
VERSION = '0.0.99'
ARCHIVE = f'openwiz-{VERSION}-{TARGET}.tar.gz'
REFUSAL = 'fetch integrity refused: Install line: openwiz-<version>-<target>.tar.gz'
MARK_RUN = b'#!/bin/sh\nprintf "ran\\n" > run-marker\n'


class InstallLineIntegrity(Bundles):
    def setUp(self):
        super().setUp()
        self.base = self.base.resolve()
        self.root = self.base / 'installed'

    def release(self, version=VERSION, source='2' * 40, program=MARK_RUN):
        archive_name = f'openwiz-{version}-{TARGET}.tar.gz'
        manifest_name = f'openwiz-{version}-{TARGET}.manifest.json'
        manifest, archive, _ = self.bundle(
            version=version, source=source, override={'openwiz': program},
            mutate=lambda value: value.update(archive=archive_name))
        raw, data = manifest.read_bytes(), archive.read_bytes()
        return {
            f'{ASSET}.manifest.json': raw,
            f'{ASSET}.sha256': f'{sha(raw)}  {ASSET}.manifest.json\n'.encode(),
            archive_name: data,
            'SHA256SUMS': f'{sha(raw)}  {manifest_name}\n{sha(data)}  {archive_name}\n'.encode(),
        }

    def command(self, *args, fetch=None):
        out = io.StringIO()
        deny_live_fetch = patch.object(entry.pull, 'fetch_bytes',
                                      side_effect=AssertionError('live fetch attempted'))
        with patch.dict(os.environ, {'HOME': str(self.base)}), deny_live_fetch:
            code = entry.main(list(args), fetch=fetch, stdout=out)
        return code, json.loads(out.getvalue())

    def download(self, files, folder, version=VERSION):
        prefix = f'{entry.pull.BASE}download/v{version}/'
        routes = {prefix + name: data for name, data in files.items()}

        def fetch(url, limit):
            self.assertIn(url, routes, 'unexpected local fixture request')
            data = routes[url]
            self.assertLessEqual(len(data), limit)
            return data

        return self.command('download', '--target', TARGET, '--dir', str(folder),
                            '--version', f'v{version}', fetch=fetch)

    def activate(self, folder):
        code, result = self.command('install', '--target', TARGET, '--assets', str(folder),
                                    '--root', str(self.root))
        self.assertEqual((code, result['outcome']), (0, 'installed'), result)

    def run_selected(self):
        subprocess.run([self.root / 'current' / 'openwiz'], cwd=self.base,
                       stdin=subprocess.DEVNULL, check=True, timeout=10)

    def assert_integrity_refusal(self, release):
        prior = self.base / 'prior'
        code, result = self.download(
            self.release('0.0.98', '1' * 40, b'#!/bin/sh\nexit 0\n'), prior, '0.0.98')
        self.assertEqual((code, result['outcome']), (0, 'downloaded'), result)
        self.activate(prior)
        (self.root / 'owner-settings.json').write_text('synthetic settings')
        selected = (self.root / 'current').readlink()
        before = snapshot(self.root)
        folder = self.base / 'candidate'

        code, result = self.download(release, folder)
        if code == 0:
            self.activate(folder)
            self.run_selected()
        self.assertFalse((self.base / 'run-marker').exists())
        self.assertEqual((self.root / 'current').readlink(), selected)
        self.assertEqual(snapshot(self.root), before)
        self.assertFalse(folder.exists())
        self.assertEqual((code, result['outcome']), (5, 'refused'), result)
        self.assertEqual(result.get('message'), REFUSAL, result['reason'])

    def test_good_release_reaches_the_execution_seam(self):
        folder = self.base / 'candidate'
        code, result = self.download(self.release(), folder)
        self.assertEqual((code, result['outcome']), (0, 'downloaded'), result)
        self.activate(folder)
        self.assertFalse((self.base / 'run-marker').exists())
        self.run_selected()
        self.assertEqual((self.base / 'run-marker').read_bytes(), b'ran\n')

    def test_changed_archive_byte_is_refused(self):
        release = self.release()
        archive = bytearray(release[ARCHIVE])
        archive[4] ^= 1
        release[ARCHIVE] = bytes(archive)
        self.assert_integrity_refusal(release)

    def test_swapped_manifest_is_refused(self):
        release = self.release()
        release[f'{ASSET}.manifest.json'] = self.release(source='3' * 40)[f'{ASSET}.manifest.json']
        self.assert_integrity_refusal(release)

    def test_checksum_for_a_different_file_is_refused(self):
        release = self.release()
        release['SHA256SUMS'] = release['SHA256SUMS'].replace(ARCHIVE.encode(), b'other.tar.gz')
        self.assert_integrity_refusal(release)


if __name__ == '__main__':
    unittest.main()
