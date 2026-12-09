#!/usr/bin/env python3
import base64
import collections.abc
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
FIX = os.path.join(HERE, 'fixtures', 'heads')
REPO, TICKET, LOGIN = 'example/heads-throwaway', 7, 'example-runner'
SECRET = 'gh' + 'p_' + 'Synthetic0Heads0Value' * 2 + '00'
KEYS = ['host', 'harness', 'model', 'date', 'driver_commit', 'kit_commit', 'outcome', 'skipped', 'kit_exit',
        'stdout', 'seconds']
EARLIER = '<!-- openwiz:status v1 -->\nagent: builder\nstate: stopped\nharness: Fake\nmodel: m\n' \
          'skills: build-ticket@0.1.2\nstep: an earlier run\ntime: 2030-01-02T03:04:05Z\n'
LINE = 'launch-fleet: look: live run due at the approved frozen head of #%d: %s (APPROVE 1). Run the kit 5 of 5.'
# SAFETY: no-op stubs first on PATH for every agent CLI, so a fixture mistake can never start a real one.
AGENT_CLIS = ('claude codex cursor-agent agent cursor pi opencode copilot goose gemini kimi qwen cline kilo kilocode '
              'crush vibe auggie kiro-cli junie amp agy oz sculpt hermes acpx droid boat room-cli runpane pane '
              'openhands devin warp grok codespaces conductor').split()
AUTH = {'GH_TOKEN': SECRET, 'GITHUB_TOKEN': SECRET, 'GH_ENTERPRISE_TOKEN': SECRET, 'GITHUB_ENTERPRISE_TOKEN': SECRET,
        'GH_HOST': 'example.invalid'}
CHECKOUT = ['kernel/live-rig/heads.py', 'kernel/live-rig/rig.py', 'kernel/live-rig/receipt.py', 'kernel/driver-kit/kit.py',
            'kernel/driver-kit/hostkey.py', 'kernel/driver-kit/hosts.json', 'kernel/driver-kit/schema.json',
            'kernel/driver-kit/fixtures/fake-harness', 'kernel/records-kit/check.py', 'kernel/records.v1.md']
DRIVER_PR_HEAD = {'adapters/template/driver': os.path.join(ROOT, 'adapters', 'template', 'driver'),
           'adapters/template/README.md': os.path.join(ROOT, 'adapters', 'template', 'README.md'),
           'adapters/template/schema.json': os.path.join(ROOT, 'adapters', 'template', 'schema.json'),
           'adapters/four/driver': os.path.join(FIX, 'four-driver'),
           'adapters/four/README.md': os.path.join(ROOT, 'adapters', 'template', 'README.md'),
           'adapters/quoting/driver': os.path.join(FIX, 'quoting-driver'),
           'adapters/quoting/README.md': os.path.join(ROOT, 'adapters', 'template', 'README.md')}


def git(cwd, *args):
    return subprocess.run(['git', '-c', 'user.name=Example', '-c', 'user.email=example@example.invalid',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null'] + list(args),
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


def load_heads():
    spec = importlib.util.spec_from_loader('heads', importlib.machinery.SourceFileLoader(
        'heads', os.path.join(HERE, 'heads.py')))
    heads = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(heads)
    return heads


def read(path):
    with open(path) as f:
        return f.read()


GH_SYNC_WRAPPER = """#!%(python)s -I
import json, os, sys, time

REAL = %(real)r
raw = sys.argv[1:]
args = raw[:-2] if raw[-2:-1] == ['--hostname'] else raw
if args[:2] == ['api', 'graphql']:
    fields = dict(a.partition('=')[::2] for a in args[3::2])
    if 'docs/agents/fleet.md' not in fields.get('query', '') and fields.get('number') == os.environ.get('HEADS_KIT_TICKET'):
        tracker = os.environ.get('KIT_TRACKER')
        state_dir = os.environ.get('OPENWIZ_TEMPLATE_STATE')
        if tracker and state_dir and os.path.isdir(state_dir):
            newest = 0
            for name in os.listdir(state_dir):
                if not name.endswith('.json'):
                    continue
                path = os.path.join(state_dir, name)
                try:
                    st = os.stat(path)
                    with open(path) as f:
                        data = json.load(f)
                except (OSError, ValueError):
                    continue
                turns = data.get('turns') or []
                last = turns[-1] if turns else None
                active = isinstance(last, dict) or (isinstance(last, int) and last > 0)
                if not data.get('stopped') and active and st.st_mtime_ns > newest:
                    newest = st.st_mtime_ns
            if newest > 0:
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    try:
                        if os.stat(tracker).st_mtime_ns >= newest:
                            break
                    except OSError:
                        pass
                    time.sleep(0.01)
os.execv(sys.executable, [sys.executable, '-I', REAL] + raw)
"""


class Heads(unittest.TestCase):
    @classmethod
    def write_gh_wrapper(cls, folder):
        path = os.path.join(folder, 'gh')
        with open(path, 'w') as f:
            f.write(GH_SYNC_WRAPPER % {'python': sys.executable, 'real': os.path.join(FIX, 'bin', 'gh')})
        os.chmod(path, 0o700)
        return path

    @classmethod
    def setUpClass(cls):
        cls._template_dir = tempfile.mkdtemp(prefix='heads-template-')
        cls._template_checkout = os.path.join(cls._template_dir, 'checkout')
        for path in CHECKOUT:
            if os.path.exists(os.path.join(ROOT, path)):
                copy(os.path.join(ROOT, path), os.path.join(cls._template_checkout, path))
        copy(os.path.join(FIX, 'listings.json'), os.path.join(cls._template_checkout, 'kernel', 'live-rig', 'listings.json'))
        copy(os.path.join(FIX, 'fleet.md'), os.path.join(cls._template_checkout, 'docs', 'agents', 'fleet.md'))
        shutil.copytree(os.path.join(FIX, 'hosts'), os.path.join(cls._template_checkout, 'kernel', 'live-rig', 'vps', 'hosts'))
        kit_copy = os.path.join(cls._template_checkout, 'kernel', 'driver-kit', 'kit.py')
        kit_src = read(kit_copy)
        assert 'self.poll = 0.05 if tracker else 10' in kit_src
        with open(kit_copy, 'w') as f:
            f.write(kit_src.replace('self.poll = 0.05 if tracker else 10', 'self.poll = 0.05', 1))
        four = os.path.join(cls._template_checkout, 'kernel', 'live-rig', 'vps', 'hosts', 'fixture-four.json')
        cfg = json.loads(read(four))
        cfg['wait'] = 2
        with open(four, 'w') as f:
            json.dump(cfg, f)
        git(cls._template_checkout, 'init', '-q', '-b', 'main')
        git(cls._template_checkout, 'add', '-A')
        git(cls._template_checkout, 'commit', '-q', '-m', 'fixture checkout')
        cls._template_kit_head = git(cls._template_checkout, 'rev-parse', 'HEAD')
        cls._template_remote = os.path.join(cls._template_dir, 'fake-remote.git')
        git(cls._template_dir, 'init', '-q', '--bare', cls._template_remote)
        git(cls._template_remote, 'config', 'uploadpack.allowAnySHA1InWant', 'true')
        git(cls._template_checkout, 'push', '-q', cls._template_remote, 'main')
        work = os.path.join(cls._template_dir, 'work')
        git(cls._template_dir, 'clone', '-q', cls._template_remote, work)
        for dst, src in DRIVER_PR_HEAD.items():
            copy(src, os.path.join(work, dst))
        git(work, 'add', '-A')
        git(work, 'commit', '-q', '-m', 'driver PR head')
        cls._template_head = git(work, 'rev-parse', 'HEAD')
        git(work, 'push', '-q', 'origin', 'HEAD:refs/pull/201/head')
        shutil.rmtree(work)
        git(cls._template_checkout, 'remote', 'add', 'origin', cls._template_remote)
        cls._stubs = os.path.join(cls._template_dir, 'stubs')
        os.makedirs(cls._stubs)
        for name in AGENT_CLIS:
            with open(os.path.join(cls._stubs, name), 'w') as f:
                f.write('#!/bin/sh\necho "%s: refused, the heads tests never start an agent CLI" >&2\nexit 1\n' % name)
            os.chmod(os.path.join(cls._stubs, name), 0o700)
        cls.write_gh_wrapper(cls._stubs)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._template_dir, ignore_errors=True)

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.checkout = os.path.join(self.folder, 'checkout')
        shutil.copytree(self._template_checkout, self.checkout, symlinks=True)
        remote = os.path.join(self.folder, 'fake-remote.git')
        shutil.copytree(self._template_remote, remote, symlinks=True)
        cfg = os.path.join(self.checkout, '.git', 'config')
        with open(cfg) as f:
            text = f.read()
        with open(cfg, 'w') as f:
            f.write(text.replace(self._template_remote, remote))
        self.hosts = os.path.join(self.checkout, 'kernel', 'live-rig', 'vps', 'hosts')
        self.kit_head = self._template_kit_head
        self.head = self._template_head
        self.assertNotEqual(subprocess.run(['git', 'cat-file', '-e', self.head], cwd=self.checkout,
                                           stderr=subprocess.DEVNULL).returncode, 0)

        self.settings = os.path.join(self.folder, 'settings.json')
        with open(self.settings, 'w') as f:
            json.dump({'repo': REPO, 'ticket': TICKET}, f)
        self.out = os.path.join(self.folder, 'out')
        self.gh_log = os.path.join(self.folder, 'gh.log')
        self.state = os.path.join(self.folder, 'gh-state')
        os.makedirs(self.state)
        tracker = os.path.join(self.folder, 'tracker.json')
        with open(tracker, 'w') as f:
            json.dump({'record_authors': ['example-bot[bot]'], 'comments': [
                {'id': 1, 'author': 'example-bot[bot]', 'updated_at': '2030-01-02T03:04:05Z', 'body': EARLIER}]}, f)
        self.comments = os.path.join(self.folder, 'comments.json')
        lead = lambda n, body: {'id': n, 'user': {'login': 'example-lead'}, 'body': body}
        with open(self.comments, 'w') as f:
            json.dump({
                '101': [lead(11, LINE % (201, '0' * 40)), lead(12, 'Earlier line above.\n' + LINE % (201, self.head))],
                '102': [lead(21, LINE % (202, self.head))],
                '103': [lead(31, 'launch-fleet: started'),
                        {'id': 32, 'user': {'login': 'someone-else'}, 'body': LINE % (203, self.head)}],
                '104': [lead(41, LINE % (204, self.head))],
                '105': [lead(51, LINE % (205, self.head))],
                '106': [lead(61, LINE % (206, self.head))]}, f)
        path = os.pathsep.join([self._stubs, os.path.join(FIX, 'bin'),
                                os.path.join(self.checkout, 'kernel', 'driver-kit', 'fixtures'), os.environ['PATH']])
        self.assertEqual({shutil.which(name, path=path) for name in AGENT_CLIS},
                         {os.path.join(self._stubs, name) for name in AGENT_CLIS})
        self.assertEqual(shutil.which('gh', path=path), os.path.join(self._stubs, 'gh'))
        self.mark = secrets.token_hex(8)
        env = {k: v for k, v in os.environ.items() if k != 'OPENWIZ_GITHUB_APP_KEY'}
        self.env = dict(env, PATH=path, KIT_TRACKER=tracker, HEADS_TEST=self.mark, HEADS_GH_LOG=self.gh_log,
                        HEADS_GH_STATE=self.state, HEADS_COMMENTS=self.comments, HEADS_KIT_REPO=REPO,
                        HEADS_KIT_TICKET=str(TICKET), HEADS_GH_LOGIN=LOGIN, **AUTH,
                        OPENWIZ_TEMPLATE_LIVE='1',
                        OPENWIZ_TEMPLATE_STATE=os.path.join(self.folder, 'template-state'))

    def tearDown(self):
        for pid in filter(str.isdigit, os.listdir('/proc') if os.path.isdir('/proc') else []):
            try:
                with open('/proc/%s/environ' % pid, 'rb') as f:
                    if ('HEADS_TEST=' + self.mark).encode() in f.read().split(b'\0'):
                        os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass
        shutil.rmtree(self.folder, ignore_errors=True)

    def heads(self, hosts, *extra, env=None, folder=None):
        with open(os.path.join(FIX, 'live-tickets.json')) as f:
            every = json.load(f)
        tickets = os.path.join(self.folder, 'live-tickets.json')
        with open(tickets, 'w') as f:
            json.dump(hosts if isinstance(hosts, dict) else {h: every[h] for h in hosts}, f)
        command = [sys.executable, '-I', os.path.join(self.checkout, 'kernel', 'live-rig', 'heads.py'),
                   '--tickets', tickets, '--hosts', folder or self.hosts, '--settings', self.settings,
                   '--out', self.out] + list(extra)
        p = subprocess.run(command, env=env or self.env, capture_output=True, text=True, timeout=300)
        return p.returncode, p.stdout, p.stderr

    def calls(self):
        if not os.path.exists(self.gh_log):
            return []
        return [json.loads(line) for line in read(self.gh_log).splitlines()]

    def writes(self):
        return [c for c in self.calls() if '-X' in c['args']]

    def kit_ran(self):
        return any(c['args'][:2] == ['api', 'graphql'] for c in self.calls())

    def found(self, suffix):
        return sorted(os.path.relpath(os.path.join(d, n), self.out)
                      for d, _, names in os.walk(self.out) for n in names if n.endswith(suffix))

    def day(self):
        days = self.found('.json')
        records = [d for d in days if d.endswith('-fake-harness-synthetic-1.json')]
        self.assertTrue(records, days)
        return records[0].split(os.sep)[0]

    def expected_comment(self):
        return read(os.path.join(FIX, 'expected-comment.md')).replace('{head}', self.head).replace(
            'posted builder status note 2\n',
            'posted builder status note 2; effort: medium reached a process the run started\n', 1)

    def expected_receipt(self, day):
        return read(os.path.join(FIX, 'expected-receipt.txt')).replace('{head}', self.head).replace(
            '{kit}', self.kit_head).replace('{date}', day)

    def test_a_ticket_with_no_frozen_head_line_from_a_record_author_is_skipped_and_starts_no_kit(self):
        for run in (1, 2):
            with self.subTest(run=run):
                code, out, err = self.heads(['fixture-nohead'], '--allow-cost', 'fixture-nohead')
                self.assertEqual((code, out), (0, 'skipped fixture-nohead: no frozen head\n'), err)
        reads = [c['args'] for c in self.calls()]
        path = 'repos/openwizdev/OpenWiz/issues/103/comments?per_page=100'
        self.assertEqual(reads[0], ['api', '-i', path])
        self.assertEqual(reads[1][:3] + reads[1][4:], ['api', '-i', '-H', path])
        self.assertTrue(reads[1][3].startswith('If-None-Match: W/"'), reads[1])
        self.assertFalse(self.kit_ran())
        self.assertEqual(self.found('.json'), ['heads-etags.json'])

    def test_a_fetched_commit_that_is_not_the_frozen_head_is_refused_and_runs_no_kit(self):
        mismatch = os.path.join(FIX, 'mismatch')
        env = dict(self.env, PATH=mismatch + os.pathsep + self.env['PATH'], HEADS_REAL_GIT=shutil.which('git'),
                   HEADS_OTHER_SHA=self.kit_head)
        code, out, err = self.heads(['fixture-five'], '--allow-cost', 'fixture-five', env=env)
        self.assertEqual((code, out), (1, 'skipped fixture-five: git fetched %s, not the frozen head %s\n' % (
            self.kit_head[:12], self.head[:12])), err)
        self.assertFalse(self.kit_ran())
        self.assertEqual(self.found('.txt'), [])

    def test_a_host_not_signed_in_is_skipped_and_starts_no_kit(self):
        code, out, err = self.heads(['fixture-signed-out'], '--allow-cost', 'fixture-signed-out')
        self.assertEqual((code, out), (0, 'skipped fixture-signed-out: not signed in: heads-signed-out\n'), err)
        self.assertNotIn('output heads.py discards', out + err)
        self.assertFalse(self.kit_ran())

    def test_a_paid_host_without_its_allow_cost_is_skipped_and_starts_no_kit(self):
        for extra in ([], ['--allow-cost', 'fixture-nohead']):
            with self.subTest(extra=extra):
                code, out, err = self.heads(['fixture-paid', 'fixture-nohead'], *extra)
                self.assertEqual((code, out), (0, 'skipped fixture-paid: cost\nskipped fixture-nohead: no frozen head\n'),
                                 err)
        self.assertFalse(self.kit_ran())

    def test_five_of_five_gives_the_exact_pr_comment_receipt_and_record_and_writes_nothing_to_github(self):
        code, out, err = self.heads(['fixture-five'], '--allow-cost', 'fixture-five')
        self.assertEqual(code, 0, err)
        day = self.day()
        receipt = 'receipts/fixture-five/%s-%s.txt' % (day, self.head[:12])
        self.assertEqual(out, ''.join([
            'ran fixture-five: 5 of 5 at %s\n' % self.head[:12],
            'would post on openwizdev/OpenWiz#201:\n', self.expected_comment(),
            'would add %s to openwizdev/WizMarket:\n' % receipt, self.expected_receipt(day)]))
        receipts = self.found('.txt')
        self.assertEqual(len(receipts), 1, receipts)
        self.assertTrue(receipts[0].endswith(receipt), receipts)
        self.assertEqual(read(os.path.join(self.out, receipts[0])), self.expected_receipt(day))
        text = read(os.path.join(self.out, day, 'fixture-five-fake-harness-synthetic-1.json'))
        record = json.loads(text)
        self.assertEqual(list(record), KEYS)
        self.assertEqual({k: record[k] for k in KEYS[:9]}, {
            'host': 'fixture-five', 'harness': 'fake-harness', 'model': 'synthetic-1', 'date': day,
            'driver_commit': self.head, 'kit_commit': self.kit_head, 'outcome': 'ran', 'skipped': None,
            'kit_exit': 0})
        self.assertIn(day, {(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=n)).strftime(
            '%Y-%m-%d') for n in (0, 1)})
        for private in (self.folder, os.path.realpath(self.folder), REPO, 'heads-throwaway', SECRET):
            self.assertNotIn(private, text + out + err)
        self.assertTrue(self.kit_ran())
        self.assertEqual(self.writes(), [])
        self.assertEqual(git(self.checkout, 'status', '--porcelain', '--untracked-files=all'), '')
        self.assertEqual(git(self.checkout, 'worktree', 'list', '--porcelain').count('worktree '), 1)

    def test_four_of_five_gives_a_comment_and_no_receipt(self):
        code, out, err = self.heads(['fixture-four'], '--allow-cost', 'fixture-four')
        self.assertEqual(code, 1, err)
        lines = out.splitlines()
        self.assertEqual(lines[:3], ['ran fixture-four: 4 of 5 at %s' % self.head[:12],
                                     'would post on openwizdev/OpenWiz#202:',
                                     '**FX2L live kit run: 4 of 5 pass**, at head `%s`' % self.head])
        self.assertIn('fail wake: builder status note 2 did not change after the wake', lines)
        self.assertNotIn('would add', out)
        self.assertEqual((self.found('.txt'), self.writes()), ([], []))

    def test_post_reaches_only_the_fake_gh_with_one_comment_per_run_and_one_wizmarket_pull_request(self):
        code, out, err = self.heads(['fixture-five', 'fixture-four'], '--allow-cost', 'fixture-five',
                                    '--allow-cost', 'fixture-four', '--post')
        self.assertEqual(code, 1, err)
        self.assertEqual({(c['hostname'], tuple(c['auth'])) for c in self.calls()}, {('github.com', ())})
        day = self.day()
        self.assertEqual(out.splitlines(), [
            'ran fixture-five: 5 of 5 at %s' % self.head[:12], 'ran fixture-four: 4 of 5 at %s' % self.head[:12],
            'posted https://github.com/openwizdev/OpenWiz/pull/201#issuecomment-901',
            'posted https://github.com/openwizdev/OpenWiz/pull/202#issuecomment-902',
            'posted https://github.com/openwizdev/WizMarket/pull/41'])
        writes = self.writes()
        self.assertEqual([c['args'][2:4] for c in writes], [
            ['POST', 'repos/openwizdev/OpenWiz/issues/201/comments'],
            ['POST', 'repos/openwizdev/OpenWiz/issues/202/comments'],
            ['POST', 'repos/openwizdev/WizMarket/forks'],
            ['POST', 'repos/%s/WizMarket/git/refs' % LOGIN],
            ['PUT', 'repos/%s/WizMarket/contents/receipts/fixture-five/%s-%s.txt' % (LOGIN, day, self.head[:12])],
            ['POST', 'repos/openwizdev/WizMarket/pulls']])
        sent = [json.loads(c['stdin']) for c in writes]
        self.assertRegex(sent[0]['body'], '^%s<!-- openwiz:heads-run [0-9a-f]{32} -->\n$' % re.escape(self.expected_comment()))
        self.assertTrue(sent[1]['body'].startswith('**FX2L live kit run: 4 of 5 pass**, at head `%s`\n' % self.head))
        branch = 'receipts-fixture-five-%s-%s' % (day, self.head[:12])
        self.assertEqual(sent[3], {'ref': 'refs/heads/' + branch, 'sha': 'c' * 40})
        self.assertEqual(base64.b64decode(sent[4].pop('content')).decode(), self.expected_receipt(day))
        self.assertEqual(sent[4]['branch'], branch)
        self.assertEqual((sent[5]['head'], sent[5]['base']), (LOGIN + ':' + branch, 'main'))
        self.assertIn('https://github.com/openwizdev/OpenWiz/pull/201#issuecomment-901', sent[5]['body'])
        for c in self.calls():
            self.assertNotIn(SECRET, json.dumps(c))
            for private in (REPO, 'heads-throwaway', self.folder):
                if c['args'][:2] != ['api', 'graphql']:
                    self.assertNotIn(private, json.dumps(c))

    def test_an_allow_cost_naming_no_listed_host_and_a_bad_tickets_file_exit_2(self):
        self.assertEqual(self.heads(['fixture-paid'], '--allow-cost', 'fixture-typo')[:2], (2, ''))
        with open(os.path.join(FIX, 'live-tickets.json')) as f:
            good = json.load(f)['fixture-paid']
        for bad in (dict(good, extra=1), dict(good, pr='205'), dict(good, listing='Bad_Id'), dict(good, id='')):
            with self.subTest(bad=bad):
                self.assertEqual(self.heads({'fixture-paid': bad})[:2], (2, ''))
        self.assertEqual(self.calls(), [])

    def test_a_frozen_head_naming_another_pr_or_a_host_with_no_config_is_skipped_and_starts_no_kit(self):
        code, out, err = self.heads({'fixture-paid': {'id': 'FX5L', 'ticket': 105, 'pr': 999, 'listing': 'fixture-paid'},
                                     'fixture-absent': {'id': 'FX7L', 'ticket': 105, 'pr': 205, 'listing': 'fixture-absent'}},
                                    '--allow-cost', 'fixture-paid')
        self.assertEqual((code, out), (0, 'skipped fixture-paid: the frozen head names #205, not the build '
                                          'PR #999\nskipped fixture-absent: no host config\n'), err)
        self.assertFalse(self.kit_ran())
        self.assertEqual(len(self.calls()), 1, self.calls())

    def test_a_full_or_paged_comment_window_is_refused_after_one_read_even_from_the_saved_etag(self):
        with open(self.comments) as f:
            comments = json.load(f)
        comments['101'] = [{'id': n, 'user': {'login': 'example-lead'}, 'body': LINE % (201, self.head) if n == 99 else
                            'a note'} for n in range(100)]
        for run in (1, 2, 3, 4):
            with open(self.comments, 'w') as f:
                json.dump(comments, f)
            if run == 3:
                os.remove(os.path.join(self.out, 'heads-etags.json'))
            code, out, err = self.heads(['fixture-five'], *(['--allow-cost', 'fixture-five'] if run > 1 else []))
            self.assertEqual((code, out), (0, 'skipped fixture-five: cost\n') if run == 1 else (
                1, 'refused fixture-five: #101 has more comments than one read gives, so its latest frozen head is unknown\n'), err)
            self.assertEqual(len(self.calls()), run, self.calls())
            comments['101'][100:] = [{'id': 100, 'user': {'login': 'example-lead'}, 'body': LINE % (201, 'e' * 40)}]
        self.assertEqual([len(c['args']) for c in self.calls()], [3, 5, 3, 5])
        self.assertFalse(self.kit_ran())

    def test_a_post_retried_after_a_lost_write_finishes_it_without_a_second_kit_run_comment_or_branch(self):
        hosts, extra = ['fixture-five', 'fixture-four'], ['--allow-cost', 'fixture-five', '--allow-cost', 'fixture-four']
        self.assertEqual(self.heads(hosts, *extra, '--post', env=dict(self.env, HEADS_LOSE='PUT', HEADS_REFUSE='pulls'))[0], 2)
        first = len(self.calls())
        self.assertEqual(self.heads(hosts, *extra, '--post', env=dict(self.env, HEADS_GH_LOGIN='example-other'))[0], 2)
        kept = read(os.path.join(self.out, 'publish.json'))
        self.assertEqual(self.heads(hosts, *extra)[:2], (1, 'would finish the publish an earlier --post left unfinished:\n'
                                                          'would open a pull request on openwizdev/WizMarket\n'))
        self.assertEqual(read(os.path.join(self.out, 'publish.json')), kept)
        code, out, err = self.heads(hosts, *extra, '--post')
        self.assertEqual((code, out), (1, 'finishing the publish an earlier --post left unfinished\n'
                                          'posted https://github.com/openwizdev/WizMarket/pull/41\n'), err)
        self.assertFalse([c for c in self.calls()[first:] if c['args'][:2] == ['api', 'graphql']])
        self.assertEqual([c['args'][2:4] for c in self.writes()], [
            ['POST', 'repos/openwizdev/OpenWiz/issues/201/comments'], ['POST', 'repos/openwizdev/OpenWiz/issues/202/comments'],
            ['POST', 'repos/openwizdev/WizMarket/forks'], ['POST', 'repos/%s/WizMarket/git/refs' % LOGIN]] +
            [['PUT', 'repos/%s/WizMarket/contents/receipts/fixture-five/%s-%s.txt' % (LOGIN, self.day(), self.head[:12])]] +
            [['POST', 'repos/openwizdev/WizMarket/pulls']] * 2)
        self.assertEqual(self.heads(hosts, *extra)[0], 1)

    def test_a_lost_comment_answer_is_found_on_resume_and_a_closed_earlier_pull_request_is_never_adopted(self):
        extra = ['--allow-cost', 'fixture-five', '--post']
        self.assertEqual(self.heads(['fixture-five'], *extra, env=dict(self.env, HEADS_LOSE='comment'))[0], 2)
        journal, calls = os.path.join(self.out, 'publish.json'), len(self.calls())
        kept = read(journal)
        for plant in (lambda p: p['comments'][0].update(body=p['comments'][0]['body'].replace('```\n', '```\npass token: '
                                                                                              + SECRET + '\n', 1)),
                      lambda p: p['receipts'][0].update(text=p['receipts'][0]['text'] + SECRET + '\n'),
                      lambda p: p['receipts'][0].update(text=p['receipts'][0]['text'] + '# repo: heads-throwaway\n'),
                      lambda p: p['receipts'][0].update(text=p['receipts'][0]['text'].replace(LOGIN, 'example-other')),
                      lambda p: p['receipts'][0].update(record=p['receipts'][0]['record'].replace('five', 'four')),
                      lambda p: p['comments'][0].pop('run')):
            plan = json.loads(kept)
            plant(plan)
            with open(journal, 'w') as f:
                json.dump(plan, f)
            self.assertEqual(self.heads(['fixture-five'], *extra)[:2], (2, ''))
            self.assertEqual(len(self.calls()), calls, self.calls()[calls:])
        with open(journal, 'w') as f:
            f.write(kept)
        rel = 'receipts/fixture-five/%s-%s.txt' % (self.day(), self.head[:12])
        self.assertEqual(self.heads(['fixture-five'], *extra[:-1])[:2], (0, ''.join([
            'would finish the publish an earlier --post left unfinished:\n', 'would post on openwizdev/OpenWiz#201:\n',
            self.expected_comment(), 'would add %s to openwizdev/WizMarket:\n' % rel, self.expected_receipt(self.day()),
            'would open a pull request on openwizdev/WizMarket\n'])))
        self.assertEqual((read(journal), len(self.calls())), (kept, calls))
        branch = 'receipts-fixture-five-%s-%s' % (self.day(), self.head[:12])
        with open(os.path.join(self.state, 'pulls.json'), 'w') as f:
            json.dump({LOGIN + ':' + branch: [{'html_url': 'https://github.com/openwizdev/WizMarket/pull/7', 'state':
                       'closed', 'head': {'label': LOGIN + ':' + branch}, 'base': {'ref': 'main'}}]}, f)
        code, out, err = self.heads(['fixture-five'], *extra, env=dict(self.env, HEADS_REFUSE='pulls'))
        self.assertEqual(len([c for c in self.writes() if c['args'][3].endswith('/comments')]), 1, out)
        self.assertEqual((code, out), (2, 'finishing the publish an earlier --post left unfinished\n'
                                          'posted https://github.com/openwizdev/OpenWiz/pull/201#issuecomment-901\n'), err)
        code, out, err = self.heads(['fixture-five'], *extra)
        self.assertEqual((code, out), (0, 'finishing the publish an earlier --post left unfinished\n'
                                          'posted https://github.com/openwizdev/WizMarket/pull/41\n'), err)
        self.assertEqual([c['args'][2:4] for c in self.writes()][-1:], [['POST', 'repos/openwizdev/WizMarket/pulls']])
        self.assertEqual(len([c for c in self.writes() if c['args'][3].endswith('/comments')]), 1)

    def test_a_blocked_override_value_is_never_fetched_from_the_environment(self):
        heads, fetched, given = load_heads(), [], []
        class Recording(collections.abc.Mapping):
            def __init__(self, values):
                self.held = values
            def __getitem__(self, name):
                fetched.append(name)
                return self.held[name]
            __iter__, __len__ = lambda self: iter(self.held), lambda self: len(self.held)
            __contains__ = lambda self, name: name in self.held
        ran = lambda *a, **k: given.append(k.get('env')) or subprocess.CompletedProcess(a, 1, '', 'refused')
        session = heads.Session(type('Args', (), {'out': self.folder, 'post': False}))
        session.login = LOGIN
        with mock.patch.object(os, 'environ', Recording(dict(AUTH, PATH='/fake', HOME='/fake'))), \
                mock.patch.object(subprocess, 'run', ran):
            given.append(heads.stored_login_env())
            heads.git('status'), heads.gh(['api', 'user']), session.receipt('h', {'listing': 'x'}, 'record', 0)
        self.assertEqual(sorted(set(fetched) & set(AUTH)), [])
        self.assertEqual([{k: e.get(k) for k in AUTH} for e in given], [dict(dict.fromkeys(AUTH),
                         GH_HOST='github.com')] * 4)

    def test_an_edited_comment_after_a_lost_answer_is_refused_and_a_skewed_clock_never_hides_one_on_page_two(self):
        extra = ['--allow-cost', 'fixture-five', '--post']
        self.assertEqual(self.heads(['fixture-five'], *extra, env=dict(self.env, HEADS_LOSE='comment'))[0], 2)
        remote, journal = os.path.join(self.state, 'comments.json'), os.path.join(self.out, 'publish.json')
        posted = json.loads(read(remote))
        edited = json.loads(read(remote))
        edited['201'][0]['body'] = edited['201'][0]['body'].replace('5 of 5 pass', '5 of 5 pass, edited')
        with open(remote, 'w') as f:
            json.dump(edited, f)
        code, out, err = self.heads(['fixture-five'], *extra)
        comment_posts = lambda: len([c for c in self.writes() if c['args'][3].endswith('/comments')])
        self.assertEqual((comment_posts(), code), (1, 2), out)
        self.assertEqual(err.splitlines()[-1], 'heads.py: an earlier comment of this run on #201 was changed, so nothing '
                                               'is posted')
        posted['201'][:0] = [{'html_url': 'u', 'body': 'other', 'user': {'login': LOGIN}, 'updated_at':
                              '2030-01-02T03:04:05Z'}] * 100
        with open(remote, 'w') as f:
            json.dump(posted, f)
        plan = json.loads(read(journal))
        plan['comments'][0]['tried'] = '2099-01-01T00:00:00Z'
        with open(journal, 'w') as f:
            json.dump(plan, f)
        code, out, err = self.heads(['fixture-five'], *extra)
        self.assertEqual((comment_posts(), code), (1, 0), out + err)
        self.assertIn('posted https://github.com/openwizdev/OpenWiz/pull/201#issuecomment-901\n', out)

    def test_help_and_a_skip_never_load_the_kit_module_or_its_credential_reads(self):
        marker = os.path.join(self.folder, 'kit-loaded')
        with open(os.path.join(self.checkout, 'kernel', 'driver-kit', 'kit.py'), 'w') as f:
            f.write('import re\nSHAPES = re.compile(r"x", re.I)\nopen(%r, "w").close()\n' % marker)
        git(self.checkout, 'commit', '-q', '-am', 'a kit that marks its loading')
        self.assertEqual(subprocess.run([sys.executable, '-I', os.path.join(self.checkout, 'kernel', 'live-rig', 'heads.py'),
                                         '--help'], env=self.env, capture_output=True, timeout=60).returncode, 0)
        self.assertEqual(self.heads(['fixture-nohead'])[:2], (0, 'skipped fixture-nohead: no frozen head\n'))
        self.assertFalse(os.path.exists(marker))

    def test_a_kit_line_quoting_any_one_private_value_is_withheld_from_the_record_and_comment(self):
        for quoted in ('heads-throwaway', REPO, '<path>', LOGIN, 'example', SECRET):
            with self.subTest(quoted=quoted):
                shutil.rmtree(self.out, ignore_errors=True)
                code, out, err = self.heads(['fixture-quoting'], '--allow-cost', 'fixture-quoting',
                                            env=dict(self.env, HEADS_QUOTE=quoted))
                self.assertEqual(code, 1, err)
                record = json.loads(read(os.path.join(self.out, self.day(), 'fixture-quoting-fake-harness-synthetic-1.json')))
                kept = 'its start output held a credential, which the kit does not show' if quoted == SECRET else 'withheld'
                self.assertEqual(record['stdout'].splitlines()[:2], [
                    'pass version: openwiz:records v1, and the schema is driver v1', 'fail start: ' + kept])
                self.assertEqual(len(record['stdout'].splitlines()), 5, record['stdout'])
                self.assertEqual(out.split('```\n', 1)[1], record['stdout'] + '```\n')
                for private in (self.folder, os.path.realpath(self.folder), 'heads-throwaway', LOGIN, SECRET, '/'):
                    self.assertNotIn(private, record['stdout'] if private == '/' else record['stdout'] + out)

    def test_hosts_outside_the_checkout_or_untracked_in_it_exit_2_and_run_nothing(self):
        self.assertEqual(self.heads(['fixture-paid'], folder=os.path.join(FIX, 'hosts'))[:2], (2, ''))
        with open(os.path.join(self.hosts, 'extra.json'), 'w') as f:
            f.write(read(os.path.join(FIX, 'hosts', 'fixture-paid.json')).replace('fixture-paid', 'fixture-extra'))
        git(self.checkout, 'add', '-A')
        git(self.checkout, 'commit', '-q', '-m', 'a tracked extra host')
        ignored = os.path.join(self.checkout, 'ignored')
        os.makedirs(ignored)
        copy(os.path.join(FIX, 'hosts', 'fixture-paid.json'), os.path.join(ignored, 'fixture-paid.json'))
        with open(os.path.join(self.checkout, '.git', 'info', 'exclude'), 'a') as f:
            f.write('ignored/\n')
        self.assertEqual(self.heads(['fixture-paid'], folder=ignored)[:2], (2, ''))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.heads(['fixture-paid'])[:2], (0, 'skipped fixture-paid: cost\n'))

    def test_the_vps_live_tickets_file_names_the_five_live_checks_their_build_prs_and_listing_ids(self):
        self.assertEqual(load_heads().load_tickets(os.path.join(HERE, 'vps', 'live-tickets.json')), {
            'Hermes': {'id': 'DW1L', 'ticket': 1990, 'pr': 2017, 'listing': 'hermes'},
            'Conductor': {'id': 'DW3L', 'ticket': 1993, 'pr': 2020, 'listing': 'conductor'},
            'Cursor': {'id': 'DW4L', 'ticket': 1995, 'pr': 2021, 'listing': 'cursor-cloud-agents'},
            'Factory': {'id': 'DW6L', 'ticket': 1999, 'pr': 2022, 'listing': 'factory'},
            'Pane': {'id': 'DW7L', 'ticket': 2001, 'pr': 2029, 'listing': 'pane'}})


class ParallelRunner(unittest.TestCase):
    def test_dynamic_runner_covers_every_test_once_and_fails_closed(self):
        discover = globals().get('discover_tests')
        self.assertIsNotNone(discover)
        planned = discover()
        expected = []
        def walk(item):
            if isinstance(item, unittest.TestSuite):
                for sub in item:
                    walk(sub)
            else:
                expected.append(item.id().removeprefix(f'{item.__module__}.'))
        walk(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
        self.assertEqual((len(planned), set(planned)), (len(set(planned)), set(expected)))
        ok_err = 'Ran 1 test in 0.001s\n\nOK\n'
        seen = []
        def ok_runner(name):
            seen.append(name)
            return subprocess.CompletedProcess([name], 0, '', ok_err)
        self.assertEqual(run_parallel(['a', 'b', 'c'], ok_runner, 2, io.StringIO(), io.StringIO()), 0)
        self.assertEqual(set(seen), {'a', 'b', 'c'})
        for bad in (
            lambda n: subprocess.CompletedProcess([n], 1 if n == 'b' else 0, '', 'FAILED\n' if n == 'b' else ok_err),
            lambda n: (_ for _ in ()).throw(subprocess.TimeoutExpired([n], 1)) if n == 'b' else subprocess.CompletedProcess([n], 0, '', ok_err),
            lambda n: subprocess.CompletedProcess([n], 0, '', '' if n == 'b' else ok_err),
        ):
            self.assertNotEqual(run_parallel(['a', 'b'], bad, 2, io.StringIO(), io.StringIO()), 0)


SLOW = ('four_of_five', 'post_reaches', 'post_retried')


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


def discover_tests(module=None):
    suite = unittest.defaultTestLoader.loadTestsFromModule(module or sys.modules[__name__])
    names = []
    def collect(item):
        if isinstance(item, unittest.TestSuite):
            for sub in item:
                collect(sub)
        else:
            names.append(item.id().removeprefix(f'{item.__module__}.'))
    collect(suite)
    return [n for n in names if any(k in n for k in SLOW)] + [n for n in names if not any(k in n for k in SLOW)]


def run_parallel(names=None, runner=None, workers=None, out=None, err=None):
    ordered = list(discover_tests() if names is None else names)
    if not ordered:
        return 1
    count = _worker_count(len(ordered)) if workers is None else max(1, min(int(workers), len(ordered)))
    env = dict(os.environ, OPENWIZ_SERIAL_TESTS='1')
    stdout = sys.stdout if out is None else out
    stderr = sys.stderr if err is None else err
    run_one = runner or (lambda name: subprocess.run(
        [sys.executable, '-I', __file__, '-v', name], env=env, capture_output=True, text=True, timeout=600))
    failed, seen = 0, set()
    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = {pool.submit(run_one, name): name for name in ordered}
        for fut in as_completed(futures):
            name = futures[fut]
            try:
                proc = fut.result()
            except Exception as exc:
                stderr.write(f'{name}: worker failed: {exc}\n')
                failed = failed or 1
                continue
            seen.add(name)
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
    if len(sys.argv) == 1 and os.environ.get('OPENWIZ_SERIAL_TESTS') != '1':
        sys.exit(run_parallel())
    unittest.main(verbosity=2)
