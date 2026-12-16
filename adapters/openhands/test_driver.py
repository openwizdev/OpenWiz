#!/usr/bin/env python3
import ast
import http.server
import importlib.machinery
import importlib.util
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
from unittest.mock import patch

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'kernel', 'driver-kit'))
import adapter_tests
from adapter_tests import tracker
sys.path.pop(0)
ROOT = os.path.join(HERE, '..', '..')
DRIVER = os.path.join(HERE, 'driver')
KIT = os.path.join(ROOT, 'kernel', 'driver-kit', 'kit.py')
KEY = 'synthetic-openhands-' + 'Kit0Value' * 2
START = {'repository': 'example/site', 'ticket': 7, 'skill': 'build-ticket', 'harness': 'claude-code',
         'model': 'Synthetic 1'}
UUID = r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}'
KIT_PASS = ['pass version: openwiz:records v1, and the schema is driver v1',
            "pass start: the run posted builder status note 2; effort: a start with it was refused, as the README's "
            'Effort: line says',
            'pass wake: the run edited builder status note 2',
            'pass stop: the run ended, and a wake after it is refused',
            'pass token: no login or token passed through the driver, and on start, wake and stop the openhands '
            'key reached its host only from the key helper, in its header']
QUALIFIED = 'openrouter/anthropic/claude-sonnet-4.6'
WOKEN = 'You were woken: read the ticket again and carry on.'


def saved(server, model, tag):
    return {'id': '00000000-0000-4000-8000-00000000000' + tag, 'name': 'saved-' + tag, 'agent_kind': 'acp',
            'scope': 'personal', 'acp_server': server, 'acp_model': model}


fixture = importlib.machinery.SourceFileLoader('fake_openhands', os.path.join(HERE, 'fixtures', 'fake_openhands.py'))
spec = importlib.util.spec_from_loader(fixture.name, fixture)
fake = importlib.util.module_from_spec(spec)
fixture.exec_module(fake)
driver_mod = adapter_tests.module(DRIVER, 'openhands_driver')
OPENHANDS_ATTRS = (
    ('STATE', lambda e: e.get('OPENWIZ_OPENHANDS_STATE') or os.path.expanduser('~/.local/state/openwiz/openhands')),
    ('POLL', lambda e: float(e.get('OPENWIZ_OPENHANDS_POLL') or 3)),
    ('WAIT', lambda e: float(e.get('OPENWIZ_OPENHANDS_WAIT') or 90)),
)


class Driver(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.mark = secrets.token_hex(8)
        self._used_subprocess = False
        self.tracker = tracker(self.folder)
        self.host = self.fake()
        self.env = dict(os.environ, KIT_TEST=self.mark, OPENWIZ_OPENHANDS_POLL='0.01',
                        OPENWIZ_OPENHANDS_STATE=self.folder, OPENWIZ_HOSTKEY_TEST_ORIGIN=self.host.origin)

    def fake(self, **kw):
        host = fake.FakeOpenHands(KEY, self.tracker, **kw)
        self.addCleanup(host.close)
        return host

    def use_host(self, **kw):
        self.host = self.fake(**kw)
        self.env['OPENWIZ_HOSTKEY_TEST_ORIGIN'] = self.host.origin

    def tearDown(self):
        if not self._used_subprocess:
            return
        try:
            pids = os.listdir('/proc')
        except FileNotFoundError:
            return
        for pid in filter(str.isdigit, pids):
            try:
                with open('/proc/%s/environ' % pid, 'rb') as f:
                    if ('KIT_TEST=' + self.mark).encode() in f.read().split(b'\0'):
                        os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass

    def driver(self, cmd, request=None, **env):
        if not sys.flags.isolated:
            self._used_subprocess = True
        code, stdout, stderr = adapter_tests.call_driver(
            driver_mod, DRIVER, cmd, request, dict(self.env, **env), OPENHANDS_ATTRS)
        self.assertEqual(stderr, '')
        self.assertIn(code, (0, 1))
        out = json.loads(stdout)
        if code:
            self.assertEqual(set(out), {'error', 'next'}, out)
        return code, out

    def started(self, **kw):
        code, out = self.driver('start', dict(START, **kw))
        self.assertEqual(code, 0, out)
        return out['run']

    def notes(self):
        with open(self.tracker) as f:
            return [c for c in json.load(f)['comments'] if 'state: working' in c['body']]

    def kit(self, model):
        self._used_subprocess = True
        p = subprocess.run([sys.executable, '-I', KIT, '--driver', DRIVER, '--repo', 'example/site', '--ticket', '7',
                            '--harness', 'claude-code', '--model', model, '--tracker', self.tracker,
                            '--wait', '8'], env=self.env, capture_output=True, text=True, timeout=300)
        return p.returncode, p.stdout.splitlines(), p.stderr

    def test_kit_passes_all_five_on_the_fake_host(self):
        for model in ('Synthetic 1', 'claude-sonnet-4.6', QUALIFIED):
            with self.subTest(model=model):
                tracker(self.folder)
                if model != 'Synthetic 1':
                    self.use_host(profiles=fake.PROFILES + [saved('claude-code', model, 'e')])
                self.assertEqual(self.kit(model=model), (0, KIT_PASS, ''))

    def test_every_request_reaches_the_host_with_the_key_header_only(self):
        run = self.started()
        self.driver('wake', {'run': run})
        self.driver('stop', {'run': run})
        self.assertTrue(self.host.requests)
        for _, path, body, auth in self.host.requests:
            self.assertEqual(auth, 'Bearer ' + KEY)
            self.assertNotIn(KEY, path + body.decode())

    def test_start_creates_one_conversation_on_the_harness_profile(self):
        run = self.started()
        self.assertRegex(run, UUID)
        self.assertEqual(list(self.host.conversations), [run])
        sent = self.host.conversations[run]['request']
        self.assertEqual(sent, {
            'conversation_id': run, 'agent_profile_id': '00000000-0000-4000-8000-00000000000b',
            'selected_repository': 'example/site', 'git_provider': 'github',
            'title': 'OpenWiz: example/site#7',
            'initial_message': {'role': 'user', 'run': True, 'content': [
                {'type': 'text', 'text': 'Build the ticket: example/site#7, with the build-ticket skill.'}]}})
        run = self.started(harness='codex', model='Synthetic 2')
        self.assertEqual(self.host.conversations[run]['request']['agent_profile_id'],
                         '00000000-0000-4000-8000-00000000000c')
        self.assertIn(('GET', '/api/agent-profiles/codex-synthetic?scope=org'), self.host.calls())

    def test_start_refuses_without_a_profile_for_the_harness(self):
        for harness, message in (('codex', 'OpenHands Cloud has no ACP agent profile for codex with model Synthetic 1'),
                                 ('gemini-cli', 'harness gemini-cli is not one OpenHands Cloud runs for OpenWiz')):
            code, out = self.driver('start', dict(START, harness=harness))
            self.assertEqual((code, out['error']), (1, message))
        self.assertEqual(self.mutations(), [])

    def test_wake_resumes_the_paused_sandbox_then_sends_the_message(self):
        run = self.started()
        self.driver('stop', {'run': self.started()})
        self.host.requests.clear()
        code, out = self.driver('wake', {'run': run})
        self.assertEqual((code, out), (0, {'run': run, 'woke': True}))
        sandbox = self.host.conversations[run]['sandbox_id']
        posts = [p for m, p in self.host.calls() if m == 'POST']
        self.assertEqual(posts, ['/api/v1/sandboxes/%s/resume' % sandbox,
                                 '/api/v1/app-conversations/%s/send-message' % run])
        self.assertEqual(self.host.conversations[run]['messages'], [WOKEN])
        self.assertEqual(len(self.notes()), 2)

    def test_wake_of_a_running_sandbox_resumes_only_if_it_pauses_during_send(self):
        self.use_host(pause_after_turn=False)
        for late_pause in (False, True):
            with self.subTest(late_pause=late_pause):
                run = self.started()
                self.host.requests.clear()
                self.host.pause_before_send = late_pause
                self.assertEqual(self.driver('wake', {'run': run}, OPENWIZ_OPENHANDS_WAIT='2'),
                                 (0, {'run': run, 'woke': True}))
                send = '/api/v1/app-conversations/%s/send-message' % run
                resume = '/api/v1/sandboxes/%s/resume' % self.host.conversations[run]['sandbox_id']
                self.assertEqual([p for _, p in self.mutations()], [send, resume, send] if late_pause else [send])
                self.assertEqual(len(self.host.conversations[run]['messages']), 1)

    def test_stop_pauses_then_deletes_and_wake_after_is_refused(self):
        run = self.started()
        self.host.requests.clear()
        code, out = self.driver('stop', {'run': run})
        self.assertEqual((code, out), (0, {'run': run, 'stopped': True}))
        sandbox = self.host.conversations[run]['sandbox_id']
        self.assertEqual([(m, p) for m, p in self.host.calls() if m != 'GET'],
                         [('POST', '/api/v1/sandboxes/%s/pause' % sandbox),
                          ('DELETE', '/api/v1/app-conversations/%s' % run)])
        self.assertTrue(self.host.conversations[run]['deleted'])
        code, out = self.driver('wake', {'run': run})
        self.assertEqual(code, 1)
        self.assertEqual(out['error'], 'run %s is stopped' % run)
        code, out = self.driver('stop', {'run': run})
        self.assertEqual((code, out), (0, {'run': run, 'stopped': True}))

    def test_stop_while_starting_waits_for_the_conversation_then_ends_it(self):
        self.use_host(starting_lookups=3)
        run = self.started()
        code, out = self.driver('stop', {'run': run})
        self.assertEqual((code, out), (0, {'run': run, 'stopped': True}))
        self.assertTrue(self.host.conversations[run]['deleted'])

    def test_a_lost_start_reply_and_unavailable_lookup_retry_the_same_run(self):
        self.use_host(lose_start=True)
        self.host.answer('GET', '/api/v1/app-conversations', 503, None, times=2)
        for _ in range(2):
            code, out = self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')
            self.assertEqual(code, 1)
            self.assertIn(next(iter(self.host.conversations)), out['error'])
        [run] = self.host.conversations
        self.assertEqual(self.driver('start', START), (0, {'run': run}))
        self.assertEqual(self.mutations(), [('POST', '/api/v1/app-conversations')])
        self.assertEqual(len(self.notes()), 1)
        self.assertEqual(self.driver('stop', {'run': run}), (0, {'run': run, 'stopped': True}))
        self.assertTrue(self.host.conversations[run]['deleted'])

    def test_rate_limited_create_allows_start_again(self):
        path = '/api/v1/app-conversations'
        self.host.answer('POST', path, 429, None, times=1)
        self.assertEqual(self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')[0], 1)
        code, out = self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')
        self.assertEqual(code, 0, out)
        self.assertEqual(out['run'], next(iter(self.host.conversations)))
        self.assertEqual(self.mutations(), [('POST', path), ('POST', path)])

    def test_stop_clears_pending_only_after_both_lookups_confirm_absence(self):
        path = '/api/v1/app-conversations'
        self.host.answer('POST', path, 503, None, times=1)
        code, out = self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')
        self.assertEqual(code, 1, out)
        run = re.search(UUID, out['error']).group(0)
        pending = os.path.join(self.folder, run + '.pending')
        self.assertEqual(self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')[0], 1)
        self.host.answer('GET', path + '/start-tasks/search', 503, None, times=1)
        self.refused('stop', run)
        self.assertTrue(os.path.isfile(pending))
        self.assertEqual(self.driver('stop', {'run': run}), (0, {'run': run, 'stopped': True}))
        self.assertFalse(os.path.exists(pending))
        code, out = self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')
        self.assertEqual(code, 0, out)
        self.assertEqual(out['run'], next(iter(self.host.conversations)))
        self.assertEqual(self.mutations(), [('POST', path), ('POST', path)])

    def test_lost_create_reply_recovers_working_task_without_second_create(self):
        self.use_host(lose_start=True, starting_lookups=100)
        path = '/api/v1/app-conversations'
        self.host.answer('GET', path, 503, None, times=1)
        self.assertEqual(self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')[0], 1)
        [run] = self.host.tasks
        self.assertEqual(self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0'), (0, {'run': run}))
        self.assertEqual(self.host.tasks[run]['status'], 'WORKING')
        self.assertFalse(os.path.exists(os.path.join(self.folder, run + '.pending')))
        self.assertEqual(self.mutations(), [('POST', path)])

    def test_lost_create_reply_with_failed_task_allows_start_again(self):
        self.use_host(lose_start=True, starting_lookups=100)
        path = '/api/v1/app-conversations'
        self.host.answer('GET', path, 503, None, times=1)
        self.assertEqual(self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')[0], 1)
        [run] = self.host.tasks
        self.host.answer('GET', path + '/start-tasks/search', 200,
                         {'items': [{'status': 'ERROR', 'app_conversation_id': run}]}, times=1)
        code, out = self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')
        self.assertEqual((code, out), (1, {'error': 'run %s never started on OpenHands Cloud' % run,
                                           'next': 'start a new run'}))
        self.assertFalse(os.path.exists(os.path.join(self.folder, run + '.pending')))
        self.host.lose_start = False
        self.assertNotEqual(self.started(), run)
        self.assertEqual(self.mutations(), [('POST', path), ('POST', path)])

    def test_lost_create_reply_with_deleted_conversation_allows_start_again(self):
        self.use_host(lose_start=True)
        path = '/api/v1/app-conversations'
        self.host.answer('GET', path, 503, None, times=1)
        self.assertEqual(self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')[0], 1)
        [run] = self.host.tasks
        self.host.conversations[run]['deleted'] = True
        code, out = self.driver('start', START, OPENWIZ_OPENHANDS_WAIT='0')
        self.assertEqual((code, out), (1, {'error': 'run %s is stopped' % run, 'next': 'start a new run'}))
        self.assertFalse(os.path.exists(os.path.join(self.folder, run + '.pending')))

    def test_stop_preserves_a_file_that_is_not_a_valid_pending_receipt(self):
        run = '00000000-0000-4000-8000-0000000000ff'
        pending = os.path.join(self.folder, run + '.pending')
        with open(pending, 'w') as f:
            f.write('unrecognized state')
        self.assertEqual(self.refused('stop', run)['error'], 'the pending start for run %s is unreadable' % run)
        with open(pending) as f:
            self.assertEqual(f.read(), 'unrecognized state')
        self.assertEqual(self.mutations(), [])

    def test_wake_deadline_after_resume_or_poll_refuses_with_retry(self):
        loader = importlib.machinery.SourceFileLoader('driver', DRIVER)
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        run = '00000000-0000-4000-8000-0000000000ff'
        for sandbox_status in ('PAUSED', 'RUNNING'):
            with self.subTest(sandbox_status=sandbox_status):
                clock = [0]
                conv = {'sandbox_status': sandbox_status, 'sandbox_id': 'sandbox-synthetic-0'}
                def act(*args, timeout, **kwargs):
                    if timeout <= 0:
                        raise module.Refused('the key helper gave no answer')
                    if args[2].endswith('/resume'):
                        clock[0] = 100
                    return 409, None
                def sleep(_):
                    clock[0] = 100
                with patch.object(module.time, 'monotonic', lambda: clock[0]), \
                        patch.object(module.time, 'sleep', sleep), patch.object(module, 'act', act), \
                        patch.object(module, 'conversation', side_effect=module.Refused('the key helper gave no answer')):
                    with self.assertRaisesRegex(module.Refused, 'sandbox did not come back'):
                        module.send(run, conv, {}, 100)

    def test_recover_start_zero_wait_keeps_request_timeout_floor(self):
        loader = importlib.machinery.SourceFileLoader('driver', DRIVER)
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        run = '00000000-0000-4000-8000-0000000000ff'
        for reply, pattern in ((('unknown', None), 'may have started'), (('failed', None), 'never started')):
            with self.subTest(state=reply[0]):
                timeouts = []

                def lookup(seen_run, timeout):
                    self.assertEqual(seen_run, run)
                    timeouts.append(timeout)
                    return reply

                with patch.object(module, 'WAIT', 0.0), \
                        patch.object(module, 'lookup', lookup), \
                        patch.object(module, 'forget_start', lambda _: None), \
                        patch.object(module.time, 'sleep', side_effect=AssertionError('must not sleep when WAIT=0')):
                    with self.assertRaisesRegex(module.Refused, pattern):
                        module.recover_start(run, 'no reply')
                self.assertEqual(len(timeouts), 1)
                self.assertGreaterEqual(timeouts[0], 5.0)
                self.assertLessEqual(timeouts[0], 110.0)

    def test_send_near_deadline_keeps_request_timeout_floor(self):
        loader = importlib.machinery.SourceFileLoader('driver', DRIVER)
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        run = '00000000-0000-4000-8000-0000000000ff'
        conv = {'sandbox_status': 'PAUSED', 'sandbox_id': 'sandbox-synthetic-0'}
        clock = [10.0]
        timeouts = []
        sends = [0]

        def act(*args, timeout, **kwargs):
            timeouts.append((args[2], timeout))
            clock[0] += 0.01
            if args[2].endswith('/send-message'):
                sends[0] += 1
                return (409, None) if sends[0] == 1 else (200, {})
            return 200, {}

        def conversation(seen_run, timeout):
            self.assertEqual(seen_run, run)
            timeouts.append(('conversation', timeout))
            clock[0] += 0.01
            return {'sandbox_status': 'RUNNING', 'sandbox_id': 'sandbox-synthetic-0'}

        with patch.object(module, 'POLL', 0.01), \
                patch.object(module.time, 'monotonic', lambda: clock[0]), \
                patch.object(module.time, 'sleep', lambda _: None), \
                patch.object(module, 'act', act), \
                patch.object(module, 'conversation', conversation):
            module.send(run, conv, {}, 10.05)
        self.assertEqual([kind for kind, _ in timeouts],
                         ['/api/v1/sandboxes/sandbox-synthetic-0/resume',
                          '/api/v1/app-conversations/%s/send-message' % run,
                          'conversation',
                          '/api/v1/app-conversations/%s/send-message' % run])
        for kind, timeout in timeouts:
            self.assertGreaterEqual(timeout, 5.0, kind)
            self.assertLessEqual(timeout, 110.0, kind)

    def test_teardown_without_proc(self):
        self._used_subprocess = True
        with patch.object(os, 'listdir', side_effect=FileNotFoundError) as mocked:
            self.tearDown()
        mocked.assert_called_once_with('/proc')

    def refused(self, cmd, run, **env):
        code, out = self.driver(cmd, {'run': run}, **env)
        self.assertEqual(code, 1, out)
        self.assertIn(run, out['error'])
        self.assertIn(run, out['next'])
        return out

    def mutations(self):
        return [(m, p) for m, p in self.host.calls() if m != 'GET']

    def test_stop_and_wake_refuse_an_unreadable_conversation_lookup(self):
        for reply in (None, {}, [], [None, None], ['x'], [{'sandbox_id': 'sandbox-synthetic-0'}],
                      [{'id': '00000000-0000-4000-8000-0000000000aa', 'sandbox_id': 'sandbox-synthetic-0',
                        'sandbox_status': 'RUNNING'}],
                      [{'id': 'RUN', 'sandbox_id': 'sandbox-synthetic-0', 'sandbox_status': 'BOGUS'}],
                      [{'id': 'RUN', 'sandbox_id': None, 'sandbox_status': 'RUNNING'}]):
            with self.subTest(reply=reply):
                run = self.started()
                self.host.requests.clear()
                body = json.loads(json.dumps(reply).replace('RUN', run))
                self.host.answer('GET', '/api/v1/app-conversations', 200, body, times=1)
                self.refused('stop', run)
                self.host.answer('GET', '/api/v1/app-conversations', 200, body, times=1)
                self.refused('wake', run)
                self.assertEqual(self.mutations(), [])

    def test_stop_and_wake_refuse_an_unreadable_task_lookup(self):
        self.use_host(starting_lookups=100)
        for reply in (None, {}, {'items': None}, {'items': ['x']}, {'items': [{'status': 'BOGUS'}]},
                      {'items': [{'status': 'READY', 'app_conversation_id': '00000000-0000-4000-8000-0000000000aa'}]},
                      {'items': [{'status': 'WORKING'}, {'status': 'WORKING'}]}):
            with self.subTest(reply=reply):
                run = self.started()
                self.host.requests.clear()
                for cmd in ('stop', 'wake'):
                    self.host.answer('GET', '/api/v1/app-conversations/start-tasks/search', 200, reply, times=1)
                    self.refused(cmd, run)
                self.assertEqual(self.mutations(), [])

    def test_a_run_absent_from_both_lookups_is_stopped_but_not_woken(self):
        run = '00000000-0000-4000-8000-0000000000ff'
        self.assertEqual(self.driver('stop', {'run': run}), (0, {'run': run, 'stopped': True}))
        self.assertEqual(self.driver('wake', {'run': run}),
                         (1, {'error': 'OpenHands Cloud has no run ' + run, 'next': 'start a new run'}))
        self.assertEqual(self.mutations(), [])

    def test_start_refuses_an_unacknowledged_create_naming_the_run(self):
        replies = (None, [], {}, {'status': 'BOGUS', 'id': 'task-synthetic'}, {'status': 'WORKING', 'id': None},
                   {'status': 'READY', 'id': 'task-synthetic', 'app_conversation_id': '00000000-0000-4000-8000-0000000000aa'})
        for ticket, reply in enumerate(replies, 10):
            with self.subTest(reply=reply):
                self.host.answer('POST', '/api/v1/app-conversations', 200, reply, times=1)
                code, out = self.driver('start', dict(START, ticket=ticket), OPENWIZ_OPENHANDS_WAIT='0')
                self.assertEqual(code, 1, out)
                run = re.search(UUID, out['error']).group(0)
                self.assertTrue(out['error'].startswith('run %s may have started: ' % run), out)
                self.assertIn(run, out['next'])

    def test_wake_refuses_an_unconfirmed_send_or_resume(self):
        for path in ('/api/v1/app-conversations/[^/]+/send-message', '/api/v1/sandboxes/[^/]+/resume'):
            for reply in ({'success': False, 'sandbox_status': 'RUNNING'}, None, {}):
                with self.subTest(path=path, reply=reply):
                    run = self.started()
                    self.host.answer('POST', path, 200, reply, times=1)
                    self.refused('wake', run)
                    self.assertEqual(self.host.conversations[run]['messages'], [])

    def test_stop_refuses_an_unconfirmed_pause_or_delete(self):
        for path, code, reply in (('/api/v1/sandboxes/[^/]+/pause', 200, {'success': False}),
                                  ('/api/v1/sandboxes/[^/]+/pause', 200, None),
                                  ('/api/v1/sandboxes/[^/]+/pause', 409, {'detail': 'synthetic conflict'}),
                                  ('/api/v1/app-conversations/[^/]+', 200, {'success': False}),
                                  ('/api/v1/app-conversations/[^/]+', 200, None)):
            with self.subTest(path=path, code=code, reply=reply):
                run = self.started()
                self.host.requests.clear()
                self.host.answer('POST' if 'sandboxes' in path else 'DELETE', path, code, reply, times=1)
                self.refused('stop', run)
                if 'sandboxes' in path:
                    self.assertNotIn('DELETE', [m for m, _ in self.mutations()])
                self.assertFalse(self.host.conversations[run]['deleted'])

    def test_stop_takes_a_pause_404_only_when_the_sandbox_is_confirmed_stopped(self):
        run = self.started()
        self.host.conversations[run]['sandbox_status'] = 'RUNNING'
        self.host.answer('POST', '/api/v1/sandboxes/[^/]+/pause', 404, {'detail': 'Item not found'}, times=1)
        self.refused('stop', run)
        self.assertNotIn('DELETE', [m for m, _ in self.mutations()])
        self.assertFalse(self.host.conversations[run]['deleted'])
        self.host.conversations[run]['sandbox_status'] = 'PAUSED'
        self.host.answer('POST', '/api/v1/sandboxes/[^/]+/pause', 404, {'detail': 'Item not found'}, times=1)
        self.assertEqual(self.driver('stop', {'run': run}), (0, {'run': run, 'stopped': True}))
        self.assertTrue(self.host.conversations[run]['deleted'])

    def test_stop_takes_a_delete_404_only_when_the_conversation_is_confirmed_gone(self):
        run = self.started()
        self.host.answer('DELETE', '/api/v1/app-conversations/[^/]+', 404, {'detail': 'Item not found'}, times=1)
        self.refused('stop', run)
        self.assertFalse(self.host.conversations[run]['deleted'])

    def test_wake_while_starting_waits_then_sends_the_follow_up(self):
        self.use_host(starting_lookups=3)
        run = self.started()
        self.assertEqual(self.driver('wake', {'run': run}), (0, {'run': run, 'woke': True}))
        self.assertEqual(self.host.conversations[run]['messages'], [WOKEN])

    def test_wake_still_starting_after_the_wait_refuses_with_a_retry(self):
        self.use_host(starting_lookups=10 ** 6)
        run = self.started()
        out = self.refused('wake', run, OPENWIZ_OPENHANDS_WAIT='0.3')
        self.assertEqual(out, {'error': 'run %s is still starting on OpenHands Cloud' % run,
                               'next': 'wake run %s again in a minute' % run})
        self.assertFalse([p for m, p in self.host.calls() if 'send-message' in p])

    def test_start_refuses_when_only_a_default_model_profile_exists(self):
        profiles = fake.PROFILES + [dict(fake.PROFILES[1], id='00000000-0000-4000-8000-00000000000d',
                                         name='claude-default', acp_model=None)]
        self.use_host(profiles=profiles)
        code, out = self.driver('start', dict(START, model='Synthetic 9'))
        self.assertEqual((code, out['error']), (1, 'OpenHands Cloud has no ACP agent profile for claude-code '
                                                   'with model Synthetic 9'))
        self.assertEqual(self.mutations(), [])
        run = self.started()
        self.assertEqual(self.host.conversations[run]['request']['agent_profile_id'],
                         '00000000-0000-4000-8000-00000000000b')

    def test_start_takes_a_provider_qualified_or_long_model_on_its_exact_profile(self):
        long_model = 'm' * 62
        self.use_host(profiles=fake.PROFILES + [saved('claude-code', QUALIFIED, 'e'), saved('codex', long_model, 'f')])
        for harness, model, chosen in (('claude-code', QUALIFIED, 'e'), ('codex', long_model, 'f')):
            with self.subTest(model=model):
                run = self.started(harness=harness, model=model)
                self.assertEqual(self.host.conversations[run]['request']['agent_profile_id'],
                                 '00000000-0000-4000-8000-00000000000' + chosen)
        self.host.requests.clear()
        for model in ('m' * 101, '/' + QUALIFIED, QUALIFIED + '/', 'openrouter//claude', 'a/-b'):
            with self.subTest(model=model):
                self.assertEqual(self.driver('start', dict(START, model=model)),
                                 (1, {'error': 'model is not valid', 'next': 'fix model as `driver schema` shows'}))
        self.assertEqual(self.host.requests, [])

    def test_start_refuses_effort_before_any_request(self):
        code, out = self.driver('start', dict(START, effort='high'))
        self.assertEqual((code, out), (1, {
            'error': 'OpenHands Cloud cannot set effort high for harness claude-code',
            'next': "this host can't set effort: remove the effort for this harness in your Models table or Roster "
                    "to run it at the host's default"}))
        self.assertEqual(self.host.key_requests, 0)
        self.assertEqual(self.host.requests, [])

    def test_inputs_off_the_schema_are_refused_before_any_request(self):
        for bad in (dict(START, token='kit-probe-not-a-login'), {k: v for k, v in START.items() if k != 'model'},
                    dict(START, ticket='7'), dict(START, repository='https://example.com/x')):
            self.assertEqual(self.driver('start', bad)[0], 1)
        for bad in ({'run': 'not a uuid'}, {'run': '../x'}, {'run': '00000000-0000-4000-8000-0000000000ff', 'x': 1}):
            for cmd in ('wake', 'stop'):
                self.assertEqual(self.driver(cmd, bad)[0], 1)
        self.assertEqual(self.host.requests, [])

    def test_a_host_error_is_a_fixed_refusal(self):
        self.env['OPENWIZ_HOSTKEY_TEST_ORIGIN'] = self.fake(served_key='synthetic-wrong-' + 'Kit0Value' * 2).origin
        code, out = self.driver('start', START)
        self.env['OPENWIZ_HOSTKEY_TEST_ORIGIN'] = self.host.origin
        self.assertEqual(code, 1)
        self.assertEqual(out['error'], 'OpenHands Cloud answered 401 to GET /api/agent-profiles')
        run = self.started()
        code, out = self.driver('wake', {'run': run})
        self.assertNotIn('synthetic-session-value', json.dumps(out))

    def test_version_and_schema(self):
        self.assertEqual(self.driver('version'), (0, {'driver': 'openhands', 'records': ['openwiz:records v1'],
                                                       'can': ['start', 'wake', 'stop']}))
        with open(os.path.join(ROOT, 'kernel', 'driver-kit', 'schema.json'), 'rb') as a, \
                open(os.path.join(HERE, 'schema.json'), 'rb') as b:
            self.assertEqual(a.read(), b.read())


FAST_POLL_FILES = (
    'adapters/openhands/fixtures/fake_openhands.py',
    'adapters/ona/fixtures/fake_ona.py',
    'adapters/capy/fixtures/fake_capy.py',
    'adapters/tembo/fixtures/fake_tembo.py',
    'tools/memo/test_memo.py',
    'extensions/chrome/bridge/test_bridge.py',
)


def _fast_poll_interval(call):
    for kw in call.keywords:
        if kw.arg == 'kwargs' and isinstance(kw.value, ast.Dict):
            for key, val in zip(kw.value.keys, kw.value.values):
                if (isinstance(key, ast.Constant) and key.value == 'poll_interval'
                        and isinstance(val, ast.Constant) and not isinstance(val.value, bool)
                        and isinstance(val.value, (int, float))):
                    return float(val.value)
    return None


def _is_threaded_serve_forever(call):
    func = call.func
    is_thread = ((isinstance(func, ast.Name) and func.id == 'Thread')
                 or (isinstance(func, ast.Attribute) and func.attr == 'Thread'))
    if not is_thread:
        return False
    target = None
    for kw in call.keywords:
        if kw.arg == 'target':
            target = kw.value
            break
    if target is None and len(call.args) >= 2:
        target = call.args[1]
    return isinstance(target, ast.Attribute) and target.attr == 'serve_forever'


class FastPollFixtureTests(unittest.TestCase):
    def test_http_test_fixtures_pass_fast_poll_interval(self):
        bare = []
        checked = 0
        for rel in FAST_POLL_FILES:
            path = os.path.join(ROOT, rel)
            with open(path, encoding='utf-8') as f:
                tree = ast.parse(f.read(), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and _is_threaded_serve_forever(node):
                    checked += 1
                    interval = _fast_poll_interval(node)
                    if interval is None or not (0 < interval <= 0.02):
                        bare.append('%s:%d' % (rel, node.lineno))
        self.assertEqual(checked, 7)
        self.assertEqual(bare, [], 'bare serve_forever sites without fast poll_interval: %r' % (bare,))
        seen = []
        real_serve = http.server.ThreadingHTTPServer.serve_forever

        def record_serve(server, poll_interval=0.5):
            seen.append(poll_interval)
            return real_serve(server, poll_interval=poll_interval)

        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        with patch.object(http.server.ThreadingHTTPServer, 'serve_forever', record_serve):
            host = fake.FakeOpenHands(KEY, tracker(folder))
            host.close()
        self.assertEqual(len(seen), 1)
        self.assertLessEqual(seen[0], 0.02)


class InProcessDriverTests(unittest.TestCase):
    def test_call_driver_surfaces_hostkey_refusals_and_preserves_state(self):
        self.assertTrue(hasattr(adapter_tests, 'call_driver'), 'adapter_tests.call_driver is missing')
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        host = fake.FakeOpenHands(KEY, tracker(folder))
        self.addCleanup(host.close)
        driver_mod = adapter_tests.module(DRIVER, 'openhands_inproc_probe')
        attrs = (
            ('STATE', lambda e: e.get('OPENWIZ_OPENHANDS_STATE') or os.path.expanduser('~/.local/state/openwiz/openhands')),
            ('POLL', lambda e: float(e.get('OPENWIZ_OPENHANDS_POLL') or 3)),
            ('WAIT', lambda e: float(e.get('OPENWIZ_OPENHANDS_WAIT') or 90)),
        )
        env = dict(os.environ, OPENWIZ_OPENHANDS_POLL='0.01', OPENWIZ_OPENHANDS_STATE=folder,
                   OPENWIZ_HOSTKEY_TEST_ORIGIN=host.origin)
        saved_env = os.environ.copy()
        saved_argv = list(sys.argv)
        saved_attrs = (driver_mod.STATE, driver_mod.POLL, driver_mod.WAIT, driver_mod.subprocess.run)

        code, out, err = adapter_tests.call_driver(driver_mod, DRIVER, 'version', None, env, attrs)
        self.assertEqual((code, err, json.loads(out)['driver']), (0, '', 'openhands'))

        bad_origin_env = dict(env, OPENWIZ_HOSTKEY_TEST_ORIGIN='https://example.com')
        code, out, err = adapter_tests.call_driver(driver_mod, DRIVER, 'start', START, bad_origin_env, attrs)
        body = json.loads(out)
        self.assertEqual((code, err), (1, ''))
        self.assertEqual(set(body), {'error', 'next'}, body)
        self.assertIn('OPENWIZ_HOSTKEY_TEST_ORIGIN', body['error'])
        self.assertTrue(body['next'].startswith('unset it:'), body)
        self.assertEqual(host.requests, [])

        wrong_key = 'synthetic-wrong-' + 'Kit0Value' * 2
        wrong_host = fake.FakeOpenHands(KEY, tracker(folder), served_key=wrong_key)
        self.addCleanup(wrong_host.close)
        code, out, err = adapter_tests.call_driver(
            driver_mod, DRIVER, 'start', START, dict(env, OPENWIZ_HOSTKEY_TEST_ORIGIN=wrong_host.origin), attrs)
        body = json.loads(out)
        self.assertEqual((code, err), (1, ''))
        self.assertEqual(set(body), {'error', 'next'}, body)
        self.assertIn('401', body['error'])
        self.assertNotIn(wrong_key, out + err)

        code, out, err = adapter_tests.call_driver(driver_mod, DRIVER, 'unknown-cmd', None, env, attrs)
        self.assertEqual((code, err, set(json.loads(out))), (1, '', {'error', 'next'}))

        self.assertEqual(os.environ, saved_env)
        self.assertEqual(sys.argv, saved_argv)
        self.assertEqual((driver_mod.STATE, driver_mod.POLL, driver_mod.WAIT, driver_mod.subprocess.run), saved_attrs)
        if sys.flags.isolated:
            hk = adapter_tests._HOSTKEY_MOD
            self.assertIsNotNone(hk)
            self.assertEqual(hk.NATIVE_TLS, ('_ssl', '_hashlib'))
            self.assertEqual(hk._key, [])
        else:
            self.assertIsNone(adapter_tests._HOSTKEY_MOD)
        self.assertFalse(adapter_tests._is_hostkey_cmd([sys.executable, adapter_tests.HOSTKEY_PATH]))
        self.assertFalse(adapter_tests._is_hostkey_cmd([sys.executable, '-I', DRIVER]))
        self.assertFalse(adapter_tests._is_hostkey_cmd([sys.executable, '-I', adapter_tests.HOSTKEY_PATH, '--extra']))

        code, out, err = adapter_tests.call_driver(driver_mod, DRIVER, 'start', START, env, attrs)
        self.assertEqual((code, err), (0, ''), out)
        self.assertIn('run', json.loads(out))

        fallback_calls = []

        def fake_subproc(argv, *args, **kwargs):
            fallback_calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 1, json.dumps({'error': 'fallback', 'next': 'retry'}), '')

        with patch.object(driver_mod.subprocess, 'run', fake_subproc), \
                patch.object(adapter_tests, '_isolated_mode', lambda: False):
            code, out, err = adapter_tests.call_driver(driver_mod, DRIVER, 'start', START, env, attrs)
        self.assertEqual((code, err), (1, ''))
        self.assertTrue(fallback_calls)

        dt = adapter_tests.module(os.path.join(ROOT, 'ci', 'driver-tests.py'), 'ci_driver_tests_probe')
        for rel, expected_min in (
            ('adapters/openhands/test_driver.py', 37),
            ('adapters/ona/test_driver.py', 31),
            ('adapters/capy/test_driver.py', 23),
            ('adapters/tembo/test_driver.py', 26),
        ):
            cases = dt.discover_unittest_cases(dt.Path(ROOT) / rel)
            self.assertIsNotNone(cases, rel)
            self.assertGreaterEqual(len(cases), expected_min, rel)

    def test_inproc_hostkey_requires_validated_loopback_origin_before_disabling_tls_guard(self):
        self.assertTrue(hasattr(adapter_tests, '_run_hostkey_inproc'), 'adapter_tests._run_hostkey_inproc is missing')
        import _ssl
        self.assertIn('_ssl', sys.modules)
        prev_hk = adapter_tests._HOSTKEY_MOD
        self.addCleanup(setattr, adapter_tests, '_HOSTKEY_MOD', prev_hk)
        hk = adapter_tests._load_hostkey()
        argv = [sys.executable, '-I', adapter_tests.HOSTKEY_PATH]
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        host = fake.FakeOpenHands(KEY, tracker(folder))
        self.addCleanup(host.close)

        def fail_run(*args, **kwargs):
            raise AssertionError('hk.run must not be reached when origin or isolation guard refuses')

        if sys.flags.isolated:
            with self.subTest(variant='missing-origin-tls-loaded'):
                with patch.object(hk, 'run', fail_run):
                    res = adapter_tests._run_hostkey_inproc(argv, b'', {})
                body = json.loads(res.stdout)
                self.assertEqual((res.returncode, res.stderr), (1, ''))
                self.assertIn('native TLS loaded before the helper cleared its environment', body['error'])
                self.assertEqual(hk.NATIVE_TLS, ('_ssl', '_hashlib'))

            with self.subTest(variant='missing-origin-tls-absent'):
                with patch.object(hk, 'NATIVE_TLS', ('_synthetic_absent_tls',)), patch.object(hk, 'run', fail_run):
                    res = adapter_tests._run_hostkey_inproc(argv, b'', {})
                body = json.loads(res.stdout)
                self.assertEqual((res.returncode, res.stderr), (1, ''))
                self.assertIn('OPENWIZ_HOSTKEY_TEST_ORIGIN', body['error'])

            for bad in ('https://example.com', 'http://127.0.0.1:0', 'http://127.0.0.1:65536',
                        'http://127.0.0.1:8080/evil', '', None, 123):
                with self.subTest(variant='invalid-origin', bad_origin=bad):
                    with patch.object(hk, 'run', fail_run):
                        res = adapter_tests._run_hostkey_inproc(argv, b'', {'OPENWIZ_HOSTKEY_TEST_ORIGIN': bad})
                    body = json.loads(res.stdout)
                    self.assertEqual((res.returncode, res.stderr), (1, ''))
                    self.assertIn('OPENWIZ_HOSTKEY_TEST_ORIGIN', body['error'])
                    self.assertEqual(hk.NATIVE_TLS, ('_ssl', '_hashlib'))

            driver_mod = adapter_tests.module(DRIVER, 'openhands_inproc_missing_origin_probe')
            attrs = (
                ('STATE', lambda e: e.get('OPENWIZ_OPENHANDS_STATE') or os.path.expanduser('~/.local/state/openwiz/openhands')),
                ('POLL', lambda e: float(e.get('OPENWIZ_OPENHANDS_POLL') or 3)),
                ('WAIT', lambda e: float(e.get('OPENWIZ_OPENHANDS_WAIT') or 90)),
            )
            planted = 'synthetic-planted-' + 'GuardKey0' * 2
            key_var = hk.registry()['openhands']['variable']
            no_origin_env = {k: v for k, v in os.environ.items() if k != 'OPENWIZ_HOSTKEY_TEST_ORIGIN'}
            no_origin_env.update(OPENWIZ_OPENHANDS_POLL='0.01', OPENWIZ_OPENHANDS_STATE=folder, **{key_var: planted})
            with self.subTest(variant='call-driver-missing-origin'):
                with patch.object(hk, 'run', fail_run):
                    code, out, err = adapter_tests.call_driver(driver_mod, DRIVER, 'start', START, no_origin_env, attrs)
                body = json.loads(out)
                self.assertEqual((code, err), (1, ''))
                self.assertIn('native TLS loaded before the helper cleared its environment', body['error'])
                self.assertNotIn(planted, out + err)
                self.assertEqual(host.requests, [])
                self.assertEqual(hk.NATIVE_TLS, ('_ssl', '_hashlib'))

            with self.subTest(variant='valid-loopback-origin'):
                valid_env = dict(no_origin_env, OPENWIZ_HOSTKEY_TEST_ORIGIN=host.origin)
                valid_env.pop(key_var, None)
                code, out, err = adapter_tests.call_driver(driver_mod, DRIVER, 'start', START, valid_env, attrs)
                self.assertEqual((code, err), (0, ''), out)
                self.assertIn('run', json.loads(out))
                self.assertEqual(hk.NATIVE_TLS, ('_ssl', '_hashlib'))
                self.assertEqual(hk._key, [])

        with self.subTest(variant='non-isolated-mode'):
            with patch.object(adapter_tests, '_isolated_mode', lambda: False), patch.object(hk, 'run', fail_run):
                res = adapter_tests._run_hostkey_inproc(argv, b'', {'OPENWIZ_HOSTKEY_TEST_ORIGIN': host.origin})
            body = json.loads(res.stdout)
            self.assertEqual((res.returncode, res.stderr), (1, ''))
            self.assertIn('isolated mode', body['error'])
            self.assertEqual(hk.NATIVE_TLS, ('_ssl', '_hashlib'))


if __name__ == '__main__':
    unittest.main()
