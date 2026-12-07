#!/usr/bin/env python3
"""The local driver's Codex usage row, on a fake `codex app-server` (no real codex runs)."""
import json
import os
import runpy
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
DRIVER = os.path.join(HERE, 'driver')
FAKE_CODEX = os.path.join(HERE, 'fixtures', 'usage-codex')
FAKE_CLAUDE = os.path.join(HERE, 'fixtures', 'usage')
SCHEMA_PATH = os.path.join(ROOT, 'contracts', 'usage.v1.schema.json')
USAGE_CHECK = os.path.join(ROOT, 'kernel', 'driver-kit', 'usage_check.py')
with open(SCHEMA_PATH, encoding='utf-8') as _f:
    SCHEMA = json.load(_f)
ERRORS = runpy.run_path(os.path.join(ROOT, 'contracts', 'fixtures', 'settings', 'test_fixtures.py'))['errors']
TOKEN = 'gh' + 'p_' + 'Synthetic0Usage0Codex' * 2 + '00'
CODEX = {'accounts': [{'label': 'main', 'harness': 'codex'}]}
READ_ONLY = ['initialize', 'initialized', 'account/rateLimits/read']


class CodexUsageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, 'home')
        os.makedirs(self.home)
        self.state = os.path.join(self.tmp.name, 'state')
        self.log = os.path.join(self.tmp.name, 'codex.jsonl')
        # Only the fakes and the interpreter's own folder: no real codex or claude can be found.
        self.env = {'PATH': os.pathsep.join((FAKE_CODEX, FAKE_CLAUDE, os.path.dirname(sys.executable))),
                    'HOME': self.home, 'OPENWIZ_LOCAL_STATE': self.state, 'FAKE_CODEX_LOG': self.log}

    def tearDown(self):
        self.tmp.cleanup()

    def run_usage(self, body=CODEX, timeout=30, **extra):
        proc = subprocess.run([sys.executable, '-I', DRIVER, 'usage'], input=json.dumps(body), capture_output=True,
                              text=True, env=dict(self.env, **extra), timeout=timeout)
        self.assertEqual((proc.returncode, proc.stderr), (0, ''))
        out = json.loads(proc.stdout)
        self.assertEqual(ERRORS(out, SCHEMA['$defs']['response'], SCHEMA), [], out)
        return out, proc.stdout

    def methods(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding='utf-8') as f:
            rows = [json.loads(line) for line in f if line.strip()]
        self.assertEqual([r for r in rows if 'forbidden' in r or 'argv' in r], [], 'the fake saw a write method')
        return [r['method'] for r in rows if 'method' in r]

    def test_signed_in_lane_comes_from_rate_limits_read_only(self):
        # catches: no Codex probe, a wrong handshake, a write method, or a wrong window mapping.
        out, raw = self.run_usage()
        self.assertEqual(out['lanes'], [{
            'lane': 'local:codex:main', 'label': 'main', 'driver': 'local', 'source': 'codex app-server',
            'status': 'signed-in', 'checked_at': out['lanes'][0]['checked_at'],
            'windows': [{'label': '5h', 'used_percent': 18, 'resets_at': '2030-01-10T21:00:00Z'},
                        {'label': 'Weekly', 'used_percent': 42, 'resets_at': '2030-01-13T00:00:00Z'}],
        }])
        self.assertEqual(self.methods(), READ_ONLY)
        for private in ('acct' + '_fake_77', 'credit-', 'example.invalid', 'mch_synthetic', 'synthetic/.codex'):
            self.assertNotIn(private, raw)

    def test_fake_fails_on_any_write_method(self):
        # catches: a fake that would let account/rateLimitResetCredit/consume pass unnoticed.
        msgs = [{'id': 1, 'method': 'initialize', 'params': {'clientInfo': {'name': 't', 'version': '0'}}},
                {'id': 2, 'method': 'account/rateLimitResetCredit/consume', 'params': {}}]
        proc = subprocess.run([os.path.join(FAKE_CODEX, 'codex'), 'app-server'], capture_output=True, text=True,
                              input=''.join(json.dumps(m) + '\n' for m in msgs), env=self.env, timeout=10)
        self.assertEqual(proc.returncode, 3)
        with self.assertRaises(AssertionError):
            self.methods()

    def test_signed_out_is_signed_out_with_no_message(self):
        # catches: a signed-out Codex reported as unavailable, zero, or with a message.
        out, _ = self.run_usage(FAKE_CODEX_MODE='signed-out')
        lane = out['lanes'][0]
        self.assertEqual((lane['status'], lane['windows']), ('signed-out', []))
        self.assertNotIn('message', lane)
        self.assertNotIn('reason', lane)
        self.assertEqual(self.methods(), READ_ONLY)

    def test_unmappable_answers_are_probe_failed_never_zero(self):
        # catches: a bad, partial, hung or non-ChatGPT answer turned into a zero or a guess.
        for mode in ('garbage', 'exit', 'no-windows', 'over-100', 'odd-window', 'same-window', 'api-key'):
            with self.subTest(mode=mode):
                out, raw = self.run_usage(FAKE_CODEX_MODE=mode, FAKE_LEAK_MARKER=TOKEN)
                lane = out['lanes'][0]
                self.assertEqual((lane['status'], lane['reason'], lane['message'], lane['windows']),
                                 ('unavailable', 'probe-failed', 'probe failed', []))
                self.assertNotIn(TOKEN, raw)
        os.remove(self.log)
        no_codex = dict(self.env, PATH=os.pathsep.join((FAKE_CLAUDE, os.path.dirname(sys.executable))))
        proc = subprocess.run([sys.executable, '-I', DRIVER, 'usage'], input=json.dumps(CODEX), capture_output=True,
                              text=True, env=no_codex, timeout=30)
        self.assertEqual(json.loads(proc.stdout)['lanes'][0]['reason'], 'probe-failed')
        self.assertEqual(self.methods(), [])

    def test_partial_and_null_reset_windows(self):
        # catches: a missing secondary window or a null reset dropped as an error or invented.
        out, _ = self.run_usage(FAKE_CODEX_MODE='primary-only')
        self.assertEqual([w['label'] for w in out['lanes'][0]['windows']], ['5h'])
        out, _ = self.run_usage(FAKE_CODEX_MODE='no-reset')
        self.assertEqual(out['lanes'][0]['windows'][1], {'label': 'Weekly', 'used_percent': 42, 'resets_at': None})

    def test_hang_is_bounded_and_leaves_no_process(self):
        # catches: a hung app-server that blocks usage or outlives it.
        started = time.monotonic()
        out, _ = self.run_usage(FAKE_CODEX_MODE='hang', timeout=60)
        self.assertLess(time.monotonic() - started, 40)
        self.assertEqual(out['lanes'][0]['reason'], 'probe-failed')
        ps = subprocess.run(['ps', '-eo', 'args'], capture_output=True, text=True).stdout
        self.assertNotIn(os.path.join(FAKE_CODEX, 'codex'), ps)

    def test_claude_rows_and_state_are_unchanged_beside_codex(self):
        # catches: the Codex row disturbing the Claude row, other harnesses, or the state folder.
        os.makedirs(self.state)
        with open(os.path.join(self.state, 'run-0123456789ab.json'), 'w', encoding='utf-8') as f:
            f.write('{"run": "run-0123456789ab", "stopped": true, "turns": []}')
        out, _ = self.run_usage({'accounts': [{'label': 'demo', 'harness': 'claude'},
                                              {'label': 'main', 'harness': 'codex'},
                                              {'label': 'row', 'harness': 'amp'}]})
        self.assertEqual([(l['lane'], l['status']) for l in out['lanes']], [
            ('local:claude:demo', 'signed-in'), ('local:codex:main', 'signed-in'), ('local:amp:row', 'unavailable')])
        self.assertEqual(os.listdir(self.state), ['run-0123456789ab.json'])

    def test_usage_check_passes_on_the_fakes(self):
        proc = subprocess.run([sys.executable, '-I', USAGE_CHECK, '--driver', DRIVER], capture_output=True,
                              text=True, env=self.env, timeout=120)
        self.assertIn('usage: pass', proc.stdout, proc.stdout + proc.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
