#!/usr/bin/env python3
import json, os, re, subprocess, sys, tempfile, time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
LOCAL = os.path.abspath(os.path.join(HERE, '..', '..'))
FIXTURES = os.path.join(LOCAL, 'fixtures')
DRIVER = os.path.join(LOCAL, 'driver')
FAKE = os.path.join(HERE, 'fake')
sys.path.insert(0, LOCAL)
from test_harnesses import CANT_SET_EFFORT, ThrowawayMachine, local

START = 'Build the ticket: example/site#7, with the build-ticket skill. Keep one status note there.'
WAKE = 'You were woken: take up example/site#7 again, with the build-ticket skill. Edit your own status note there.'
SID = '00000000-0000-4000-8000-000000000000'
MODEL = 'synthetic-1'
PRINT = ['--print', '--output-format', 'stream-json', '--trust', '--model', MODEL]
RESUME = ['--print', '--output-format', 'stream-json', '--trust', '--resume', SID]
CASES = [
    (2, 'an unknown option', PRINT + ['--effort', 'high', START]),
    (2, 'the hidden --new-session-id', PRINT + ['--new-session-id', SID, START]),
    (2, 'a --model with no value', ['--print', '--output-format', 'stream-json', '--trust', '--model']),
    (2, 'an empty --model', ['--print', '--output-format', 'stream-json', '--trust', '--model', '', '--force', START]),
    (2, 'a blank --model', ['--print', '--output-format', 'stream-json', '--trust', '--model', '   ', '--force', START]),
    (2, '--model on --resume', PRINT + ['--resume', SID, '--force', WAKE]),
    (2, 'a login in argv (--api-key)', PRINT + ['--api-key', 'synthetic-login-value', '--force', START]),
    (2, 'a joined login in argv (--api-key=)', ['--api-key=synthetic-login-value'] + PRINT + ['--force', START]),
    (2, 'an --output-format outside its choices', ['--print', '--output-format', 'ndjson', '--trust', '--model',
                                                  MODEL, START]),
    (2, 'a --sandbox outside its choices', PRINT + ['--sandbox', 'on', START]),
    (2, 'a --mode outside its choices', PRINT + ['--mode', 'agent', START]),
    (2, 'a --header without a colon', PRINT + ['--header', 'missing-colon', START]),
    (2, 'a -H without a colon', PRINT + ['-H', 'missing-colon', START]),
    (2, 'a --header= without a colon', PRINT + ['--header=missing-colon', START]),
    (2, 'a --header with an empty name', PRINT + ['--header', ': value', START]),
    (2, 'a --header with a blank name', PRINT + ['--header', '   : value', START]),
    (2, 'a --header with whitespace in the name', PRINT + ['--header', 'Bad Name: value', START]),
    (2, 'a bad second --header after a valid one', PRINT + ['--header', 'X-Test: ok', '--header', 'missing-colon',
                                                            START]),
    (2, 'a bad first --header before a valid one', PRINT + ['--header', 'missing-colon', '--header', 'X-Test: ok',
                                                            START]),
    (2, '--stream-partial-output without stream-json', ['--print', '--output-format', 'json', '--trust',
                                                        '--stream-partial-output', '--model', MODEL, START]),
    (2, '--resume with --continue', RESUME + ['--continue', '--force', WAKE]),
    (2, 'a bare --resume in print mode', ['--print', '--output-format', 'stream-json', '--trust', WAKE, '--resume']),
    (2, 'a wake prompt without --resume', PRINT + ['--force', WAKE]),
    (2, 'a start prompt with --resume', RESUME + ['--force', START]),
    (3, 'the login command', ['login']),
    (3, 'the json output format', ['--print', '--output-format', 'json', '--trust', '--model', MODEL, START]),
    (3, 'a run without --print', ['--output-format', 'stream-json', '--trust', '--model', MODEL, START]),
    (3, 'a run with no --model on start', ['--print', '--output-format', 'stream-json', '--trust', START]),
    (1, 'an untrusted workspace', ['--print', '--output-format', 'stream-json', '--model', MODEL, START]),
]
SIGNED_OUT = {
    '1': "Error: Authentication required. Please run 'agent login' first, or set CURSOR_API_KEY environment variable.",
    'authenticate': "Authentication required. Please run 'agent login' to authenticate.",
    'not-authenticated': 'Not authenticated. Run agent login or set CURSOR_API_KEY.',
}
LIMIT_LINE = 'ConnectError: [resource_exhausted] Resource exhausted'
OTHER_LIMITS = (
    LIMIT_LINE,
    'Error: Rate limit exceeded. Please try again later.',
    "You've hit your usage limit for this billing period.",
    'Usage limit exceeded',
)
NOT_LIMITS = (
    'Cannot use this model: synthetic-9. Available models: sonnet-4, gpt-5',
    'Workspace Trust Required: pass --trust, --yolo, or -f if you trust this directory',
    *SIGNED_OUT.values(),
)
TIMED = '''import importlib.machinery, importlib.util, os, sys
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_loader('local', importlib.machinery.SourceFileLoader('local', %r))
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)
t.SELF = os.path.abspath(__file__)
t.limit_jitter = lambda: 0.0
def no_sleep(seconds, run):
    with open(os.environ['CURSOR_WAITS'], 'a') as f:
        f.write('%%.1f\\n' %% seconds)
    return not t.limit_stop_requested(run)
t.limit_sleep = no_sleep
t.main()
'''


def run(args, **extra):
    env = dict(os.environ, FAKE_CLI_LIB=FIXTURES, PYTHONDONTWRITEBYTECODE='1')
    env.update(extra)
    return subprocess.run([sys.executable, '-I', FAKE] + args, env=env, capture_output=True, text=True, timeout=30)


def stream_assistant(text):
    return json.dumps({'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': text}]},
                       'session_id': SID}, separators=(',', ':'))


def until(ready, wait=20):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if ready():
            return True
        time.sleep(0.1)
    return ready()


def refuses_allowlist():
    with tempfile.TemporaryDirectory(prefix='cursor-allowlist-') as tmp:
        bin_dir, state = os.path.join(tmp, 'bin'), os.path.join(tmp, 'state')
        repo = os.path.join(tmp, 'repos', 'example', 'site', 'docs', 'agents')
        for d in (bin_dir, state, repo):
            os.makedirs(d, mode=0o700)
        os.symlink(FAKE, os.path.join(bin_dir, 'agent'))
        os.symlink(os.path.join(FIXTURES, 'gh'), os.path.join(bin_dir, 'gh'))
        with open(os.path.join(repo, 'fleet.md'), 'w') as f:
            f.write('# Fleet\n\n| Setting | Value |\n| --- | --- |\n| Harness permission mode | `allowlist` |\n')
        with open(os.open(os.path.join(state, 'approvals.json'), os.O_WRONLY | os.O_CREAT, 0o600), 'w') as f:
            json.dump({'example/site': {'cursor': 'allowlist'}}, f)
        record = os.path.join(tmp, 'rec')
        env = dict(os.environ, PATH=os.pathsep.join([bin_dir, os.environ.get('PATH', '')]),
                   OPENWIZ_LOCAL_STATE=state, OPENWIZ_LOCAL_SETTLE='1',
                   FAKE_REPOS=os.path.join(tmp, 'repos'), FAKE_CLI_LIB=FIXTURES,
                   FAKE_CLI_RECORD=record, FAKE_CLI_RECORD_ONLY='1', PYTHONDONTWRITEBYTECODE='1')
        req = {'repository': 'example/site', 'ticket': 7, 'skill': 'build-ticket',
               'harness': 'cursor', 'model': MODEL}
        p = subprocess.run([sys.executable, '-I', DRIVER, 'start'], input=json.dumps(req),
                           env=env, capture_output=True, text=True, timeout=30)
        try:
            out = json.loads(p.stdout)
        except ValueError:
            out = {}
        if p.returncode == 0 and 'run' in out:
            subprocess.run([sys.executable, '-I', DRIVER, 'stop'], input=json.dumps(out),
                           env=env, capture_output=True, text=True, timeout=30)
        return p.returncode == 1 and 'not one its row lists' in out.get('error', '') and not os.path.exists(record)


def main():
    failed = 0

    def check(ok, message):
        nonlocal failed
        print('%s %s' % ('pass' if ok else 'fail', message))
        failed += not ok

    with open(os.path.join(HERE, 'row.json')) as f:
        row = json.load(f)

    check(row['modes'] == {'force': ['--force']}, 'row.json requires explicit force mode')
    check('--model' not in row['wake'] and row['start'][row['start'].index('--model') + 1:][:1] == ['{model}'],
          'row.json passes {model} on start and omits --model on wake')
    check(row.get('login_env') == 'CURSOR_API_KEY', 'row.json names login_env CURSOR_API_KEY')
    check(isinstance(row.get('effort'), str) and row['effort'].startswith('none: ')
          and '2026.11.22-e9042b2' in row['effort'], 'row.json declares effort none at Cursor CLI 2026.11.22-e9042b2')
    check(row.get('daemon', 'none') != 'none', 'row.json names the detached shell background process')
    try:
        local.check_row(dict(row), 'cursor')
        check(True, 'driver accepts row.json')
    except Exception as e:
        check(False, 'driver accepts row.json: %s' % e)

    limit = row.get('limit')
    check(bool(limit), 'row.json declares AD2 limit pattern')
    if limit:
        for line in OTHER_LIMITS:
            check(bool(re.search(limit, line, re.I)), 'limit pattern matches %r' % line)
        for line in NOT_LIMITS + (stream_assistant(LIMIT_LINE),):
            check(not re.search(limit, line, re.I), 'limit pattern ignores %r' % line)
        got = local.detect_limit(['{"type":"system"}', LIMIT_LINE], row, now=1795460000.0)
        check(bool(got and got['kind'] == 'limit' and got['reset_at'] is None),
              'driver detect_limit reads ConnectError resource_exhausted')

    for mode, line in SIGNED_OUT.items():
        check(bool(local.signed_out_by_row(row, line + '\n')), 'signed_out matches %s' % mode)
        check(not local.signed_out_by_row(row, stream_assistant(line) + '\n'),
              'signed_out ignores JSON-quoted %s' % mode)

    for want, what, args in CASES:
        got = run(args, FAKE_CLI_SIGNED_OUT='1').returncode
        check(got == want, '%s: exit %d' % (what, got))

    p = run(PRINT + ['--force', '--header', 'X-Test: ok', '-H', 'X-Two: a:b', START], FAKE_CLI_SIGNED_OUT='1')
    check(p.returncode == 1 and "Please run 'agent login'" in p.stdout, 'valid --header and -H reach the turn')
    check(refuses_allowlist(), 'driver refuses allowlist approval')

    with tempfile.TemporaryDirectory(prefix='cursor-fake-') as tmp:
        rec = os.path.join(tmp, 'calls')
        st = run(PRINT + ['--force', START], FAKE_CLI_RECORD_ONLY='1', FAKE_CLI_RECORD=rec)
        try:
            sid = json.loads(st.stdout.strip()).get('session_id')
        except ValueError:
            sid = None
        wk = run(['--print', '--output-format', 'stream-json', '--trust', '--resume', sid or '', '--force', WAKE],
                 FAKE_CLI_RECORD_ONLY='1', FAKE_CLI_RECORD=rec)
        check(st.returncode == 0 and bool(sid) and wk.returncode == 0,
              'fake accepts start with --model and wake with --resume and no --model')
        for mode, expected in SIGNED_OUT.items():
            srec = os.path.join(tmp, 'signed-' + mode)
            sp = run(PRINT + ['--force', START], FAKE_CLI_SIGNED_OUT=mode, FAKE_CLI_RECORD_ONLY='1',
                     FAKE_CLI_RECORD=srec)
            check(sp.returncode == 1 and sp.stdout.strip() == expected and not os.path.exists(srec),
                  'fake signed_out (%s) exits 1 before recording' % mode)
        lp = run(PRINT + ['--force', START], FAKE_CLI_LIMIT='now', FAKE_CLI_RECORD=os.path.join(tmp, 'lim'))
        check(lp.returncode == 1 and lp.stderr.strip() == LIMIT_LINE, 'fake limit=now prints resource_exhausted')

    with ThrowawayMachine(os.path.dirname(HERE), 'cursor', 'agent', FAKE, 'force') as machine:
        for mode in SIGNED_OUT:
            code, out = machine.start(FAKE_CLI_SIGNED_OUT=mode)
            check(code == 1 and 'the harness is not signed in (exit 1)' in out.get('error', '')
                  and 'agent login' in out.get('next', '') and 'CURSOR_API_KEY' in out.get('next', ''),
                  'driver signed_out (%s) names agent login and CURSOR_API_KEY' % mode)
        for mode, line in SIGNED_OUT.items():
            code, out = machine.start(FAKE_CLI_RECORD_ONLY='1', FAKE_CLI_QUIET='1',
                                      FAKE_CLI_PRELUDE=stream_assistant(line))
            ok = code == 0 and 'run' in out and machine.driver('stop', out)[0] == 0
            check(ok, 'driver allows stream-json quoting signed_out (%s)' % mode)
        for level in ('off', 'low', 'medium', 'high', 'xhigh', 'max'):
            check(machine.start_refused_starting_nothing(lambda out: out.get('next') == CANT_SET_EFFORT,
                                                         None, level, FAKE_CLI_RECORD_ONLY='1'),
                  'driver refuses effort %s starting nothing' % level)
        machine.forget_calls()
        timed = os.path.join(machine.folder, 'driver-no-wait')
        with open(timed, 'w') as f:
            f.write('#!%s\n' % sys.executable + TIMED % machine.driver_path)
        os.chmod(timed, 0o700)
        waits = os.path.join(machine.folder, 'waits')
        req = {'repository': 'example/site', 'ticket': 7, 'skill': 'build-ticket', 'harness': 'cursor', 'model': MODEL}
        code, out = machine.driver('start', req, timed, FAKE_CLI_LIMIT='first', CURSOR_WAITS=waits)
        check(code == 0 and 'run' in out, 'AD2 limit start accepted')
        if code == 0 and 'run' in out:
            resumed = until(lambda: [r['turn'] for r in machine.records()] == ['first', 'woken'])
            turns = machine.records()
            log = machine.log(out['run'])
            check(resumed and turns[0]['session'] == turns[1]['session'] and '--model' not in turns[1]['argv']
                  and turns[1]['argv'][turns[1]['argv'].index('--resume') + 1] == turns[0]['session'],
                  'AD2 limit resumes once on same session without --model')
            check(LIMIT_LINE in log and 'driver: limit; waiting until' in log,
                  'AD2 limit logs resource_exhausted and driver wait')
            woke_note = resumed and until(lambda: 'woke and read the ticket again' in open(machine.tracker).read())
            check(woke_note and 'model: %s' % MODEL in open(machine.tracker).read(),
                  'AD2 resumed turn keeps recorded model')
            waited = open(waits).read().split() if os.path.exists(waits) else []
            check(waited == ['60.0'], 'AD2 limit waited once for 60.0s')
            check(machine.driver('stop', out, timed, CURSOR_WAITS=waits)[0] == 0, 'AD2 limit run stops cleanly')

    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
