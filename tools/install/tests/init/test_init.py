#!/usr/bin/env python3
import base64
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
INIT = ROOT / 'tools/install/setup/init.py'
spec = importlib.util.spec_from_file_location('setup_onboard_check',
                                              ROOT / 'tools/install/tests/setup-onboard-contract/check.py')
contract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)
_init_spec = importlib.util.spec_from_file_location('openwiz_init', INIT)
init_mod = importlib.util.module_from_spec(_init_spec)
_init_spec.loader.exec_module(init_mod)
_gh_spec = importlib.util.spec_from_file_location('openwiz_init_fake_gh', HERE / 'fake_gh.py')
fake_gh_mod = importlib.util.module_from_spec(_gh_spec)
_gh_spec.loader.exec_module(fake_gh_mod)

CODE = 'synthetic-owner/synthetic-app'
COMPANION = 'synthetic-owner/synthetic-app-brain'
RECORDS_LABELS = re.findall(r'^\| `([a-z-]+)` \|', (ROOT / 'kernel/records.v1.md').read_text()
                            .split('## 1. Labels', 1)[1].split('\n## ', 1)[0], re.M)
FACTORY_LABELS = ['openwiz'] + RECORDS_LABELS
FILES = {'.openwiz/brain/README.md', '.openwiz/brain/settings.json',
         '.openwiz/brain/grills/README.md', '.openwiz/brain/decisions/README.md'}


def repository(full_name, visibility, **extra):
    owner = full_name.split('/')[0]
    value = {'full_name': full_name, 'private': visibility == 'private', 'visibility': visibility,
             'default_branch': 'main', 'permissions': {'push': True}, 'owner': {'login': owner, 'type': 'User'},
             'description': None, 'homepage': None, 'labels': [], 'pulls': [],
             'branches': {'main': {'README.md': 'Synthetic app.\n'}}}
    value.update(extra)
    return value


class Init(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='openwiz-init-test-'))
        os.chmod(self.base, 0o700)
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        shutil.copy(HERE / 'fake_gh.py', self.bin / 'gh')
        os.chmod(self.bin / 'gh', 0o700)
        self.world_file = self.base / 'world.json'
        memory = Path('/dev/shm')
        self.state_root = Path(tempfile.mkdtemp(
            prefix='openwiz-init-state-',
            dir=memory if sys.platform == 'linux' and memory.is_dir() else None))
        self.addCleanup(shutil.rmtree, self.state_root, ignore_errors=True)
        self.state = self.state_root / 'state'
        self.world({CODE.lower(): repository(CODE, 'private')})

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def world(self, repos=None, faults=(), user='synthetic-owner'):
        if repos is None:
            world = self.read()
            world['faults'] = list(faults)
        else:
            world = {'user': {'login': user, 'type': 'User'}, 'repos': repos, 'faults': list(faults), 'log': []}
        self.world_file.write_text(json.dumps(world))

    def read(self):
        return json.loads(self.world_file.read_text())

    def edit(self, change):
        world = self.read()
        change(world)
        self.world_file.write_text(json.dumps(world))

    def _in_process_init(self, argv, env):
        gh_bin = str(self.bin / 'gh')
        real_run = subprocess.run

        def dispatch(cmd, *a, **kw):
            if cmd and cmd[0] == gh_bin:
                if not os.path.isfile(gh_bin):
                    raise FileNotFoundError(gh_bin)
                raw_in = kw.get('input')
                text_in = '' if raw_in is None else (raw_in.decode('utf-8') if isinstance(raw_in, bytes) else raw_in)
                out_buf, err_buf = io.StringIO(), io.StringIO()
                fake_gh_mod.WORLD = str(self.world_file)
                fake_gh_mod.INCLUDE = True
                old_stdin = sys.stdin
                sys.stdin = io.StringIO(text_in)
                try:
                    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                        rc = fake_gh_mod.main(list(cmd[1:]))
                finally:
                    sys.stdin = old_stdin
                return subprocess.CompletedProcess(cmd, rc, out_buf.getvalue().encode('utf-8'),
                                                   err_buf.getvalue().encode('utf-8'))
            return real_run(cmd, *a, **kw)

        out_buf, err_buf = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(init_mod.subprocess, 'run', side_effect=dispatch), \
                contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            try:
                document, code = init_mod.main(list(argv)), 0
            except init_mod.Exit as done:
                document, code = done.document, done.code
            except init_mod.store.Refused:
                document, code = init_mod.error(10, 'store_unavailable',
                                                'The private setup state is unusable.').document, 10
            except (OSError, ValueError):
                document, code = init_mod.error(
                    1, 'read_failed', 'Init could not complete safely; nothing more was written.').document, 1
        return subprocess.CompletedProcess(
            [sys.executable, '-I', str(INIT), *argv], code,
            json.dumps(document, sort_keys=True) + '\n', err_buf.getvalue())

    def init(self, *args, expect=0, repository=CODE, via_subprocess=False):
        env = {'PATH': f'{self.bin}:/usr/bin:/bin', 'HOME': str(self.base / 'home'),
               'OPENWIZ_STATE_DIR': str(self.state), 'FAKE_GH_WORLD': str(self.world_file)}
        argv = ['--repository', repository, '--json', *args]
        if via_subprocess:
            result = subprocess.run([sys.executable, '-I', str(INIT), *argv],
                                    env=env, capture_output=True, text=True, timeout=60)
        else:
            result = self._in_process_init(argv, env)
        self.assertEqual(result.returncode, expect, result.stdout + result.stderr)
        self.assertEqual(result.stderr, '')
        document = json.loads(result.stdout)
        if document['schema'] == 'openwiz.setup-onboard.v1':
            report = contract.check(document)
            self.assertEqual(report.problems, [], document)
            self.assertEqual(report.failures, [], document)
        return document

    def writes(self):
        return [call for call in self.read()['log'] if call[0] != 'GET']

    def apply(self, preview, expect=0, via_subprocess=False):
        return self.init('--yes', '--operation', preview['operation_id'], expect=expect, via_subprocess=via_subprocess)

    def files(self, name, branch='openwiz/brain'):
        return self.read()['repos'][name.lower()]['branches'].get(branch, {})

    def saved(self):
        return json.loads((self.state / 'setup/state.json').read_text())

    def test_private_code_keeps_the_brain_in_repository_through_one_visible_proposal(self):
        preview = self.init(via_subprocess=True)
        self.assertEqual((preview['outcome'], preview['brain']['location']), ('proposed', 'in_repository'))
        self.assertEqual(self.writes(), [], 'a preview writes nothing on GitHub')
        self.assertIn(CODE, preview['report_line'])
        applied = self.apply(preview, via_subprocess=True)
        self.assertEqual(applied['outcome'], 'applied')
        self.assertEqual([e['kind'] for e in applied['effects']], ['create_label', 'open_pull_request'])
        self.assertEqual(applied['pull_requests'], [{'repository': CODE, 'number': 1, 'visible': True,
                                                     'state': 'open'}])
        written = self.files(CODE)
        self.assertEqual(set(written) - {'README.md'}, FILES)
        content = ''.join(written[f] for f in FILES)
        for private in (str(self.state), str(self.base), preview['operation_id'], 'thr_', 'OPENWIZ_STATE_DIR'):
            self.assertNotIn(private, content)
        settings = json.loads(written['.openwiz/brain/settings.json'])
        self.assertEqual(settings['brain_location'], 'in_repository')
        self.assertEqual(self.read()['repos'][CODE.lower()]['branches']['main'],
                         {'README.md': 'Synthetic app.\n'}, 'only proposed, never pushed to main')
        self.assertEqual(self.saved()['brain'], applied['brain'])

    def test_init_sets_up_the_records_v1_labels_and_keeps_the_owners_own(self):
        self.assertEqual(RECORDS_LABELS, ['spec', 'ready-for-agent', 'ready-for-human', 'needs-info', 'held'])
        owners = {'color': '000000', 'description': 'The owner meaning'}
        self.world({CODE.lower(): repository(CODE, 'private', labels=['needs-info', 'bug'],
                                             label_details={'needs-info': owners})})
        preview = self.init()
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.apply(preview)['outcome'], 'applied')
        code = self.read()['repos'][CODE.lower()]
        made = ['openwiz', 'spec', 'ready-for-agent', 'ready-for-human', 'held']
        self.assertEqual(code['labels'], ['needs-info', 'bug'] + made)
        self.assertEqual([c for c in self.writes() if c[1] == f'repos/{CODE}/labels'],
                         [['POST', f'repos/{CODE}/labels']] * len(made))
        self.assertEqual(code['label_details']['needs-info'], owners)
        for name in made:
            with self.subTest(label=name):
                self.assertRegex(code['label_details'][name]['color'], '^[0-9a-f]{6}$')
                self.assertTrue(code['label_details'][name]['description'])
        before = self.read()
        again = self.init()
        self.assertEqual(self.apply(again)['outcome'], 'applied')
        after = self.read()
        self.assertEqual((after['repos'], self.writes()), (before['repos'], [c for c in before['log'] if c[0] != 'GET']))

    def test_a_refused_label_fails_the_effect_and_opens_no_proposal(self):
        for existing, refused in (([], 'openwiz'), (['openwiz'], 'spec')):
            with self.subTest(label=refused):
                shutil.rmtree(self.state, ignore_errors=True)
                self.world({CODE.lower(): repository(CODE, 'private', labels=list(existing))},
                           faults=[{'method': 'POST', 'path': f'repos/{CODE}/labels', 'mode': 422, 'times': 1}])
                failed = self.apply(self.init(), expect=5)
                self.assertEqual((failed['outcome'], failed['reason_code']), ('refused', 'effect_denied'))
                code = self.read()['repos'][CODE.lower()]
                self.assertNotIn(refused, code['labels'])
                self.assertEqual(code['pulls'], [])
                self.assertNotIn('openwiz/brain', code['branches'])

    def test_a_label_made_concurrently_counts_as_applied_and_stays_theirs(self):
        theirs = {'color': '000000', 'description': 'Made by someone else'}
        self.world(faults=[{'method': 'POST', 'path': f'repos/{CODE}/labels', 'mode': 'taken', 'times': 1,
                            'body': theirs}])
        self.assertEqual(self.apply(self.init())['outcome'], 'applied')
        code = self.read()['repos'][CODE.lower()]
        self.assertEqual(code['labels'], FACTORY_LABELS)
        self.assertEqual(code['label_details']['openwiz'], theirs)
        before = self.read()
        self.assertEqual(self.apply(self.init())['outcome'], 'applied')
        self.assertEqual(self.read()['repos'], before['repos'])
        self.assertEqual(self.writes(), [c for c in before['log'] if c[0] != 'GET'])

    def test_public_code_gets_a_linked_private_companion_and_no_private_content(self):
        self.world({CODE.lower(): repository(CODE, 'public')})
        preview = self.init()
        self.assertEqual(preview['brain']['brain_repository'], COMPANION)
        self.assertEqual(self.writes(), [])
        applied = self.apply(preview)
        self.assertEqual([e['kind'] for e in applied['effects']],
                         ['create_companion', 'link_companion', 'create_label', 'open_pull_request',
                          'merge_pull_request'])
        companion = self.read()['repos'][COMPANION.lower()]
        self.assertEqual((companion['private'], companion['homepage']), (True, f'https://github.com/{CODE}'))
        self.assertEqual(set(self.files(COMPANION)), FILES)
        code = self.read()['repos'][CODE.lower()]
        self.assertEqual(code['branches'], {'main': {'README.md': 'Synthetic app.\n'}}, 'public code untouched')
        self.assertEqual(code['labels'], FACTORY_LABELS)
        self.assertEqual(sum(1 for call in self.writes() if call[1].startswith(f'repos/{CODE}/')), len(FACTORY_LABELS),
                         'only the labels are written on public code')
        self.assertEqual(applied['private_content_written'], 'brain_repository')

    def test_a_companion_created_in_this_apply_merges_its_brain_proposal_once(self):
        self.world({CODE.lower(): repository(CODE, 'public')})
        preview = self.init()
        self.assertEqual([e['kind'] for e in preview['effects']], ['create_companion', 'link_companion',
                                                                    'create_label', 'open_pull_request',
                                                                    'merge_pull_request'])
        self.assertEqual(self.writes(), [])
        applied = self.apply(preview)
        self.assertEqual((applied['outcome'], applied['pull_requests']),
                         ('applied', [{'repository': COMPANION, 'number': 1, 'visible': True, 'state': 'merged'}]))
        self.assertEqual([e for e in applied['effects'] if e['kind'] == 'merge_pull_request'],
                         [{'kind': 'merge_pull_request', 'repository': COMPANION, 'phase': 'applied',
                           'effect_count': 1, 'attempts': 1, 'reconciliation': 'none'}])
        log = self.read()['log']
        merges = [i for i, call in enumerate(log) if call == ['PUT', f'repos/{COMPANION}/pulls/1/merge']]
        self.assertEqual(len(merges), 1)
        opened = log.index(['POST', f'repos/{COMPANION}/pulls'])
        self.assertIn(['GET', f'repos/{COMPANION}/pulls/1'], log[opened:merges[0]],
                      'the pull request is read back before the merge')
        self.assertEqual(set(self.files(COMPANION, 'main')), FILES)
        self.assertEqual(self.read()['repos'][CODE.lower()]['branches'], {'main': {'README.md': 'Synthetic app.\n'}})
        calls = len(self.writes())
        self.assertEqual(self.apply(preview)['pull_requests'][0]['state'], 'merged')
        shutil.rmtree(self.state)
        fresh = self.init()
        self.assertEqual(fresh['effects'], [])
        self.assertEqual(self.apply(fresh)['pull_requests'][0]['state'], 'merged')
        self.assertEqual(len(self.writes()), calls, 'a repeated init writes and merges nothing')

    def test_an_existing_companion_or_private_code_leaves_the_proposal_open_for_the_user(self):
        companion = repository(COMPANION, 'private', description=f'OpenWiz private brain for {CODE}',
                               homepage=f'https://github.com/{CODE}')
        for name in ('existing companion', 'private code', 'companion made after the preview'):
            with self.subTest(name):
                shutil.rmtree(self.state, ignore_errors=True)
                repos = {CODE.lower(): repository(CODE, 'private' if name == 'private code' else 'public')}
                if name == 'existing companion':
                    repos[COMPANION.lower()] = dict(companion)
                self.world(repos)
                preview = self.init()
                if name == 'companion made after the preview':
                    self.assertIn('merge_pull_request', [e['kind'] for e in preview['effects']])
                    self.edit(lambda w: w['repos'].update({COMPANION.lower(): dict(companion)}))
                applied = self.apply(preview)
                self.assertNotIn('merge_pull_request', [e['kind'] for e in applied['effects']])
                self.assertEqual([p['state'] for p in applied['pull_requests']], ['open'])
                self.assertEqual([c for c in self.writes() if c[1].endswith('/merge')], [])

    def test_a_refused_or_changed_proposal_is_left_open_for_the_user(self):
        merge = f'repos/{COMPANION}/pulls/1/merge'
        for name, mode in (('refused', 405), ('changed after a lost reply', 'drop')):
            with self.subTest(name):
                shutil.rmtree(self.state, ignore_errors=True)
                self.world({CODE.lower(): repository(CODE, 'public')},
                           faults=[{'method': 'PUT', 'path': merge, 'mode': mode, 'times': 1}])
                preview = self.init()
                if mode == 'drop':
                    self.assertEqual(self.apply(preview, expect=6)['outcome'], 'uncertain')
                    self.edit(lambda w: w['repos'][COMPANION.lower()]['pulls'][0].update(base='other'))
                applied = self.apply(preview)
                self.assertEqual((applied['outcome'], applied['reason_code']), ('applied', 'brain_proposed'))
                self.assertEqual((applied['effects'][-1]['kind'], applied['effects'][-1]['phase']),
                                 ('merge_pull_request', 'refused'))
                self.assertEqual(applied['pull_requests'][0]['state'], 'open')
                self.assertEqual(self.files(COMPANION, 'main'), {})
                self.assertEqual([c for c in self.writes() if c[1] == merge], [['PUT', merge]])

    def test_a_resumed_apply_merges_only_the_companion_and_proposal_this_operation_made(self):
        brain = 'openwiz/brain'
        theirs = {'number': 1, 'state': 'open', 'head': brain, 'base': 'main', 'title': 'Theirs', 'body': ''}
        ours = repository(COMPANION, 'private', description=f'OpenWiz private brain for {CODE}')

        def collaborator_pull(w):
            w['repos'][COMPANION.lower()]['branches'][brain] = {'.openwiz/brain/README.md': 'Theirs.\n'}
            w['repos'][COMPANION.lower()]['pulls'].append(theirs)
        cases = (
            ('collaborator proposal', {'method': 'POST', 'path': f'repos/{CODE}/labels', 'mode': 'drop'},
             collaborator_pull),
            ('companion made elsewhere', {'method': 'POST', 'path': 'user/repos', 'mode': 'drop'},
             lambda w: w['repos'].update({COMPANION.lower(): dict(ours, id=7)})),
            ('companion replaced', {'method': 'POST', 'path': f'repos/{CODE}/labels', 'mode': 'drop'},
             lambda w: w['repos'][COMPANION.lower()].update(id=7)),
            ('proposal pushed to', {'method': 'PUT', 'path': f'repos/{COMPANION}/pulls/1/merge', 'mode': 'drop'},
             lambda w: w['repos'][COMPANION.lower()]['pulls'][0].update(sha='a' * 40)))
        for name, fault, change in cases:
            with self.subTest(name):
                shutil.rmtree(self.state, ignore_errors=True)
                self.world({CODE.lower(): repository(CODE, 'public')}, faults=[dict(fault, times=1)])
                preview = self.init()
                self.assertEqual(self.apply(preview, expect=6)['outcome'], 'uncertain')
                self.edit(change)
                main = self.files(COMPANION, 'main')
                done = self.apply(preview)
                self.assertEqual((done['outcome'], done['reason_code']), ('applied', 'brain_proposed'))
                self.assertEqual(done['pull_requests'][0]['state'], 'open')
                self.assertNotIn(('merge_pull_request', 'applied'),
                                 [(e['kind'], e['phase']) for e in done['effects']])
                self.assertEqual(self.files(COMPANION, 'main'), main)
                self.assertEqual([c for c in self.writes() if c[1].endswith('/merge')],
                                 [['PUT', f'repos/{COMPANION}/pulls/1/merge']] if fault['method'] == 'PUT' else [])

    def test_the_contract_refuses_a_merge_outside_a_companion_created_in_the_same_apply(self):
        examples = json.loads((ROOT / 'tools/install/tests/setup-onboard-contract/fixtures/cases.json')
                              .read_text())['examples']
        merged = examples['init-public-new-companion-merged']['document']
        merge = merged['effects'][-1]
        self.assertEqual((merged['effects'][0]['kind'], merge['kind']), ('create_companion', 'merge_pull_request'))
        self.assertEqual(contract.check(merged).problems, [])
        private = copy.deepcopy(examples['init-private']['document'])
        private['effects'].append(dict(merge, repository=CODE))
        private['pull_requests'][0]['state'] = 'merged'
        for name, change in (('no creation', lambda d: d['effects'].pop(0)),
                             ('creation uncertain', lambda d: d['effects'][0].update(phase='uncertain', effect_count=0)),
                             ('creation only proposed', lambda d: d['effects'][0].update(
                                 phase='proposed', effect_count=0, attempts=0)),
                             ('creation of another repository', lambda d: d['effects'][0].update(repository=CODE)),
                             ('pull request still open', lambda d: d['pull_requests'][0].update(state='open')),
                             ('private code', lambda d: d.update(copy.deepcopy(private)))):
            with self.subTest(name):
                doc = copy.deepcopy(merged)
                change(doc)
                self.assertEqual(contract.check(doc).problems, ['phase_effect_mismatch:merge_pull_request'])

    def test_unknown_or_ambiguous_visibility_refuses_before_any_write(self):
        cases = {'internal': repository(CODE, 'internal'),
                 'contradictory': dict(repository(CODE, 'public'), private=True),
                 'missing': {k: v for k, v in repository(CODE, 'private').items() if k != 'visibility'},
                 'unreadable': dict(repository(CODE, 'private'), hidden=True),
                 'renamed': dict(repository(CODE, 'private'), full_name='synthetic-owner/other-name')}
        for name, repo in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.state, ignore_errors=True)
                self.world({CODE.lower(): repo})
                refused = self.init(expect=5)
                self.assertEqual((refused['outcome'], refused['reason_code'], refused['brain']),
                                 ('refused', 'visibility_unknown', None))
                self.assertEqual(self.writes(), [])
        self.world({CODE.lower(): repository(CODE, 'private')}, faults=[{'method': 'GET', 'path': f'repos/{CODE}',
                                                                         'mode': 'drop', 'times': 1}])
        self.assertEqual(self.init(expect=5)['reason_code'], 'visibility_unknown')
        self.assertEqual(self.writes(), [])

    def test_unsafe_or_conflicting_companions_refuse_with_nothing_written(self):
        long = 'synthetic-owner/' + 'a' * 95
        cases = {
            'companion_conflict': ({CODE.lower(): repository(CODE, 'public'),
                                    COMPANION.lower(): repository(COMPANION, 'public')}, CODE, 'synthetic-owner'),
            'foreign': ({CODE.lower(): repository(CODE, 'public'),
                         COMPANION.lower(): repository(COMPANION, 'private', description='Someone else')},
                        CODE, 'synthetic-owner'),
            'companion_name_unsafe': ({long.lower(): repository(long, 'public')}, long, 'synthetic-owner'),
            'companion_owner_mismatch': ({CODE.lower(): repository(CODE, 'public')}, CODE, 'synthetic-helper'),
        }
        for name, (repos, target, login) in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.state, ignore_errors=True)
                self.world(repos, user=login)
                before = copy.deepcopy(self.read()['repos'])
                refused = self.init(expect=5, repository=target)
                self.assertEqual(refused['reason_code'], 'companion_conflict' if name == 'foreign' else name)
                self.assertEqual(self.writes(), [])
                self.assertEqual(self.read()['repos'], before)

    def test_denied_companion_creation_stops_before_any_private_content(self):
        self.world({CODE.lower(): repository(CODE, 'public')},
                   faults=[{'method': 'POST', 'path': 'user/repos', 'mode': 403, 'times': 9}])
        preview = self.init()
        refused = self.apply(preview, expect=5)
        self.assertEqual((refused['reason_code'], refused['private_content_written']), ('companion_denied', 'none'))
        self.assertEqual(self.writes(), [['POST', 'user/repos']])
        self.assertNotIn(COMPANION.lower(), self.read()['repos'])
        self.assertNotIn('brain', self.saved())

    def test_lost_replies_stay_uncertain_until_read_back_then_complete_once(self):
        steps = ['user/repos', f'repos/{COMPANION}', f'repos/{CODE}/labels', f'repos/{COMPANION}/contents/',
                 f'repos/{COMPANION}/pulls', f'repos/{COMPANION}/pulls/1/merge']
        methods = {'user/repos': 'POST', f'repos/{COMPANION}': 'PATCH', f'repos/{CODE}/labels': 'POST',
                   f'repos/{COMPANION}/contents/': 'PUT', f'repos/{COMPANION}/pulls': 'POST',
                   f'repos/{COMPANION}/pulls/1/merge': 'PUT'}
        for mode in ('lose', 'drop'):
            for path in steps:
                with self.subTest(mode=mode, path=path):
                    shutil.rmtree(self.state, ignore_errors=True)
                    self.world({CODE.lower(): repository(CODE, 'public')},
                               faults=[{'method': methods[path], 'path': path, 'mode': mode, 'times': 1}])
                    preview = self.init()
                    uncertain = self.apply(preview, expect=6)
                    self.assertEqual(uncertain['outcome'], 'uncertain')
                    calls = len(self.writes())
                    again = self.init(expect=6)
                    self.assertEqual(again['operation_id'], preview['operation_id'])
                    self.assertEqual(len(self.writes()), calls, 'a preview never retries')
                    done = self.apply(preview)
                    self.assertEqual(done['outcome'], 'applied')
                    world = self.read()
                    self.assertEqual(sum(1 for c in world['log'] if c == ['POST', 'user/repos']),
                                     2 if (mode, path) == ('drop', 'user/repos') else 1)
                    self.assertEqual(len(world['repos'][COMPANION.lower()]['pulls']), 1)
                    unattributed = mode == 'lose' and path in ('user/repos', f'repos/{COMPANION}/pulls')
                    self.assertEqual(done['pull_requests'][0]['state'], 'open' if unattributed else 'merged')
                    self.assertEqual(sum(1 for c in world['log'] if c[1].endswith('/merge')),
                                     0 if unattributed else
                                     2 if (mode, path) == ('drop', f'repos/{COMPANION}/pulls/1/merge') else 1)
                    self.assertEqual(world['repos'][CODE.lower()]['labels'], FACTORY_LABELS)
                    self.assertEqual(set(world['repos'][COMPANION.lower()]['branches']['openwiz/brain']), FILES)
                    retried = [e for e in done['effects'] if e['attempts'] > 1]
                    self.assertTrue(all(e['reconciliation'] == 'provider_read_back' for e in retried))
                    self.assertTrue(all(e['effect_count'] == 1 for e in done['effects']))

    def test_repeat_init_reconciles_existing_work_and_never_overwrites_it(self):
        first = self.apply(self.init())
        calls = len(self.writes())
        again = self.init()
        self.assertEqual((again['outcome'], again['operation_id']), ('applied', first['operation_id']))
        self.assertEqual(len(self.writes()), calls)
        shutil.rmtree(self.state)
        self.edit(lambda w: w['repos'][CODE.lower()]['branches']['openwiz/brain'].update(
            {'.openwiz/brain/README.md': 'Owner edit.\n'}))
        fresh = self.init()
        self.assertEqual(fresh['effects'], [])
        self.assertEqual(self.apply(fresh)['pull_requests'][0]['number'], 1)
        self.assertEqual(len(self.writes()), calls)
        self.assertEqual(self.files(CODE)['.openwiz/brain/README.md'], 'Owner edit.\n')
        shutil.rmtree(self.state)
        self.edit(lambda w: w['repos'][CODE.lower()].update(pulls=[]))
        conflict = self.apply(self.init(), expect=5)
        self.assertEqual(conflict['reason_code'], 'owner_work_conflict')
        self.assertEqual(self.files(CODE)['.openwiz/brain/README.md'], 'Owner edit.\n')
        shutil.rmtree(self.state)
        self.edit(lambda w: w['repos'][CODE.lower()].update(
            pulls=[{'number': 1, 'state': 'closed', 'head': 'openwiz/brain'}]))
        self.assertEqual(self.init(expect=5)['reason_code'], 'proposal_closed')

    def test_apply_acts_only_on_the_exact_current_preview(self):
        self.assertEqual(self.init('--yes', '--operation', '0' * 32, expect=8)['reason_code'], 'operation_stale')
        preview = self.init()
        self.edit(lambda w: w['repos'][CODE.lower()].update(private=False, visibility='public'))
        self.assertEqual(self.apply(preview, expect=8)['reason_code'], 'operation_stale')
        self.assertEqual(self.writes(), [])
        usage = self.init('--yes', expect=2)
        self.assertEqual((usage['schema'], usage['error']['kind']), ('openwiz.cli-error.v1', 'usage'))

    def test_the_brain_location_setting_moves_through_the_same_proposal_rules(self):
        self.apply(self.init())
        self.edit(lambda w: w['repos'][CODE.lower()].update(private=False, visibility='public'))
        calls = len(self.writes())
        moved = self.init()
        self.assertEqual((moved['outcome'], moved['brain']['location']), ('proposed', 'companion'))
        self.assertEqual(len(self.writes()), calls)
        self.assertEqual(self.saved()['brain']['location'], 'in_repository', 'unchanged until applied')
        applied = self.apply(moved)
        self.assertEqual(self.saved()['brain'], applied['brain'])
        settings = json.loads(self.files(COMPANION)['.openwiz/brain/settings.json'])
        self.assertEqual((settings['brain_location'], settings['code_repository']), ('companion', CODE))

    def test_apply_revalidates_the_destination_before_any_content_write(self):
        companion = repository(COMPANION, 'private', description=f'OpenWiz private brain for {CODE}',
                               homepage=f'https://github.com/{CODE}')
        for change in ('public', 'hidden'):
            with self.subTest(change):
                shutil.rmtree(self.state, ignore_errors=True)
                self.world({CODE.lower(): repository(CODE, 'public'), COMPANION.lower(): dict(companion)})
                preview = self.init()
                self.assertEqual([e['kind'] for e in preview['effects']], ['create_label', 'open_pull_request'])
                self.edit(lambda w: w['repos'][COMPANION.lower()].update(
                    {'private': False, 'visibility': 'public'} if change == 'public' else {'hidden': True}))
                refused = self.apply(preview, expect=5)
                self.assertEqual((refused['outcome'], refused['reason_code']), ('refused', 'brain_not_private'))
                self.assertEqual(self.read()['repos'][COMPANION.lower()]['branches'], companion['branches'])
                self.assertEqual(self.read()['repos'][COMPANION.lower()]['pulls'], [])
                self.assertNotIn('brain', self.saved())

    def test_only_an_open_or_merged_proposal_counts_as_success(self):
        self.world(faults=[{'method': 'POST', 'path': f'repos/{CODE}/pulls', 'mode': 'lose', 'times': 1}])
        preview = self.init()
        self.apply(preview, expect=6)
        close = lambda w: w['repos'][CODE.lower()]['pulls'][0].update(state='closed')
        self.edit(close)
        resumed = self.apply(preview, expect=5)
        self.assertEqual(resumed['reason_code'], 'proposal_closed')
        self.assertEqual(len(self.read()['repos'][CODE.lower()]['pulls']), 1, 'never replaced')
        self.assertNotIn('brain', self.saved())
        shutil.rmtree(self.state)
        self.world({CODE.lower(): repository(CODE, 'private')})
        done = self.apply(self.init())
        self.edit(close)
        self.assertEqual(self.init(expect=5)['reason_code'], 'proposal_closed')
        repeat = self.apply(done, expect=5)
        self.assertEqual(repeat['reason_code'], 'proposal_closed')
        self.assertEqual(len(self.read()['repos'][CODE.lower()]['pulls']), 1)
        self.edit(lambda w: w['repos'][CODE.lower()]['pulls'][0].update(merged_at='2026-01-01T00:00:00Z'))
        merged = self.apply(done)
        self.assertEqual(merged['pull_requests'][0]['state'], 'merged')


class BrainReference(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / 'tools/install/setup'))
        import store
        self.store = store
        self.base = Path(tempfile.mkdtemp(prefix='openwiz-brain-test-'))

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def brain(self, **change):
        value = {'location': 'companion', 'code_repository': CODE, 'code_visibility': 'public',
                 'brain_repository': COMPANION, 'brain_visibility': {'known': 'private'},
                 'visibility_basis': 'github_repository_read', 'folder': '.openwiz/brain',
                 'setting': 'brain_location',
                 'decision_repositories': {'public': {'owner': 'synthetic-owner', 'name': 'synthetic-app'},
                                           'private': {'owner': 'synthetic-owner',
                                                       'name': 'synthetic-app-brain'}}}
        value.update(change)
        return value

    def test_existing_projects_and_valid_references_pass_unsafe_ones_refuse(self):
        state = self.store.empty()
        self.store.validate(state)
        self.store.validate(dict(state, brain=None))
        self.store.validate(dict(state, brain=self.brain()))
        self.store.validate(dict(state, brain=self.brain(
            location='in_repository', code_visibility='private', brain_repository=CODE,
            decision_repositories=None)))
        for bad in (self.brain(brain_repository=CODE.upper()),
                    self.brain(brain_visibility={'known': 'public'}),
                    self.brain(code_visibility='private'),
                    self.brain(decision_repositories=None),
                    self.brain(location='in_repository', code_visibility='private', decision_repositories=None),
                    dict(self.brain(), token='synthetic')):
            with self.subTest(bad=bad):
                with self.assertRaises(self.store.Refused):
                    self.store.validate(dict(state, brain=bad))

    def test_the_project_check_resolves_the_brain_reference(self):
        spec = importlib.util.spec_from_file_location('openwiz_setup', ROOT / 'tools/install/setup/setup.py')
        setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(setup)
        bin_dir = self.base / 'bin'
        bin_dir.mkdir()
        shutil.copy(HERE / 'fake_gh.py', bin_dir / 'gh')
        os.chmod(bin_dir / 'gh', 0o700)
        world = self.base / 'world.json'
        record = json.dumps({'schema': 'openwiz.brain-settings.v1', 'brain_location': 'companion',
                             'code_repository': CODE, 'brain_repository': COMPANION})

        def resolve(companion, selected=CODE):
            world.write_text(json.dumps({'user': {'login': 'synthetic-owner', 'type': 'User'}, 'faults': [],
                                         'log': [], 'repos': {COMPANION.lower(): companion}}))
            saved = dict(os.environ)
            os.environ.update(PATH=f'{bin_dir}:/usr/bin:/bin', FAKE_GH_WORLD=str(world))
            try:
                return setup.check_brain(self.brain(), selected)
            finally:
                os.environ.clear()
                os.environ.update(saved)
        merged = repository(COMPANION, 'private', branches={'main': {'.openwiz/brain/settings.json': record}})
        self.assertEqual(setup.check_brain(None, CODE), 'project_verified')
        self.assertEqual(resolve(dict(merged, hidden=True), selected='synthetic-owner/other-app'),
                         'project_verified')
        self.assertEqual(resolve(merged), 'project_verified')
        self.assertEqual(resolve(dict(merged, private=False, visibility='public')), 'project_settings_missing')
        self.assertEqual(resolve(repository(COMPANION, 'private', branches={
            'main': {}, 'openwiz/brain': {'.openwiz/brain/settings.json': record}})), 'project_settings_missing')
        self.assertEqual(resolve(dict(merged, hidden=True)), 'project_settings_missing')



MODELS = """## Models

One table for every agent the fleet starts, in the models contract's form (`openwiz.models.v1`).

| Role | Harness | Model | Effort | `room-cli thread spawn` flags |
| --- | --- | --- | --- | --- |
| Orchestrator | Claude Code | Synthetic | High | `--provider claude-code --model syn-claude --reasoning-level high` |
| Builder | Claude Code | Synthetic | High | `--provider claude-code --model syn-claude --reasoning-level high` |
| Reviewer | Codex | Synthetic | Medium | `--provider codex --model vendor/syn-codex --reasoning-level medium` |
| Small builder | follows Builder | | | |
| Fixer | follows Builder | | | |

Source: synthetic owner, 2026-11-20.

"""


class ConnectSettings(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('openwiz_setup', ROOT / 'tools/install/setup/setup.py')
        self.setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.setup)
        self.older = (ROOT / 'tools/install/tests/fixtures/install-connections/consumer/docs/agents/fleet.md').read_text()
        start, end = self.older.index('## Builder\n'), self.older.index('## Test commands')
        self.models = self.older[:start] + MODELS + self.older[end:]

    def test_a_filled_models_table_is_usable_settings(self):
        self.assertTrue(self.setup.fleet_settings_usable(self.older), 'the older tables still pass')
        self.assertTrue(self.setup.fleet_settings_usable(self.models))
        self.assertTrue(self.setup.fleet_settings_usable(self.models.replace('| Fixer | follows Builder | | | |\n', '')))
        start = self.models.index('## Test commands')
        for older in ('## Builder\n\nMoving to the Models table.\n\n', self.older[self.older.index('## Reviewer\n'):
                      self.older.index('## Test commands')].replace('Source: synthetic owner, 2026-11-06.\n', '')):
            with self.subTest(older=older[:12]):
                self.assertTrue(self.setup.fleet_settings_usable(self.models[:start] + older + self.models[start:]))

    def test_an_unfilled_or_broken_models_table_is_not_settings(self):
        builder = '| Builder | Claude Code | Synthetic | High | `--provider claude-code --model syn-claude --reasoning-level high` |'
        reviewer = '| Reviewer | Codex | Synthetic | Medium | `--provider codex --model vendor/syn-codex --reasoning-level medium` |'
        for name, text in (
                ('placeholder', self.models.replace('| Synthetic | High | `--provider claude-code --model syn-claude',
                                                    '| <model> | High | `--provider claude-code --model syn-claude', 1)),
                ('no source', self.models.replace('Source: synthetic owner, 2026-11-20.\n', '')),
                ('no reviewer row', self.models.replace(reviewer + '\n', '')),
                ('empty effort', self.models.replace(builder, builder.replace('| High |', '| |'))),
                ('flags broken', self.models.replace(builder, builder.replace('--model syn-claude', '--model  syn-claude'))),
                ('model id broken', self.models.replace(reviewer, reviewer.replace('vendor/syn-codex', 'vendor//syn'))),
                ('reviewer follows', self.models.replace(reviewer, '| Reviewer | follows Builder | | | |')),
                ('reviewer follows, filled', self.models.replace(reviewer, reviewer.replace('| Codex |', '| follows Builder |'))),
                ('fixer follows, leftover cells', self.models.replace(
                    '| Fixer | follows Builder | | | |',
                    '| Fixer | follows Builder | Synthetic | High | `--provider codex --model syn --reasoning-level high` |')),
                ('header', self.models.replace('| Effort |', '| Level |')),
                ('two headings', self.models + '## Models\n\nOld.\n'),
                ('no test commands', self.models.replace('## Test commands', '## Commands'))):
            with self.subTest(name):
                self.assertFalse(self.setup.fleet_settings_usable(text))

if __name__ == '__main__':
    unittest.main()
