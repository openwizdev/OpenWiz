#!/usr/bin/env python3
import importlib.util, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = os.path.join(HERE, 'fake')
LIB = os.path.join(HERE, '..', '..', 'fixtures')
ID = 'ses_0a1b2c3d4e5fSynthetic00'
M = 'example/synthetic-1'
START = 'Build the ticket: example/site#7, with the build-ticket skill. Keep one status note there.'
WAKE = 'You were woken: take up example/site#7 again, with the build-ticket skill. Edit your own status note there; ' \
       'post no second one.'
REFUSED = {
    'run --attach, which uses a server someone else started': ['run', '--attach', 'http://localhost:4096', '--format',
                                                               'json', '--model', M, '--', START],
    'run --port': ['run', '--port', '4096', '--format', 'json', '--model', M, '--', START],
    'run --variant, which the row never passes': ['run', '--format', 'json', '--model', M, '--variant', 'high', '--',
                                                  START],
    'a --format other than json': ['run', '--format', 'default', '--model', M, '--', START],
    'a --format the CLI does not know': ['run', '--format', 'yaml', '--model', M, '--', START],
    'a start with no --model': ['run', '--format', 'json', '--', START],
    'a start with no prompt': ['run', '--format', 'json', '--model', M, '--'],
    'a prompt not after --': ['run', '--format', 'json', '--model', M, START],
    'a second prompt word': ['run', '--format', 'json', '--model', M, '--', START, 'more'],
    'an unknown flag': ['run', '--format', 'json', '--model', M, '--yes', '--', START],
    'the serve command': ['serve', '--port', '4096'],
    'no run subcommand': ['--format', 'json', '--model', M, '--', START],
    'a wake with no session id': ['run', '--session', '--format', 'json', '--model', M, '--', WAKE],
    'a session id that starts with a dash': ['run', '--session', '-x', '--format', 'json', '--model', M, '--', WAKE],
    '--continue instead of the session id': ['run', '--continue', '--format', 'json', '--model', M, '--', WAKE],
    'a wake prompt on a start line': ['run', '--format', 'json', '--model', M, '--', WAKE],
    'a start prompt on a wake line': ['run', '--session', ID, '--format', 'json', '--model', M, '--', START],
}
failures = []


def check(what, ok):
    print('%s opencode row: %s' % ('pass' if ok else 'fail', what))
    if not ok:
        failures.append(what)


env = dict(os.environ, FAKE_CLI_LIB=LIB)
for what, argv in sorted(REFUSED.items()):
    p = subprocess.run([sys.executable, FAKE] + argv, env=env, capture_output=True, text=True, timeout=30)
    check('the fake exits 2 on ' + what, p.returncode == 2)
ACCEPTED = {
    'the row\'s start line': ['run', '--format', 'json', '--model', M, '--', START],
    'the row\'s start line with --auto': ['run', '--format', 'json', '--model', M, '--auto', '--', START],
    'the row\'s wake line': ['run', '--session', ID, '--format', 'json', '--model', M, '--', WAKE],
}
with tempfile.TemporaryDirectory(prefix='opencode-row-') as folder:
    record = dict(env, FAKE_CLI_RECORD=os.path.join(folder, 'rec'), FAKE_CLI_RECORD_ONLY='1')
    for what, argv in sorted(ACCEPTED.items()):
        p = subprocess.run([sys.executable, FAKE] + argv, env=record, capture_output=True, text=True, timeout=30)
        check('the fake takes ' + what, p.returncode == 0)
p = subprocess.run([sys.executable, FAKE, '--help'], env=env, capture_output=True, text=True, timeout=30)
check('the fake\'s --help names only the two run forms', p.returncode == 0 and p.stdout.count('opencode run ') == 2)

def load_runner():
    spec = importlib.util.spec_from_file_location('row_runner', os.path.join(HERE, '..', '..', 'test_harnesses.py'))
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner


runner = load_runner()


def model_reaches_both_turns(model):
    with runner.ThrowawayMachine(os.path.join(HERE, '..'), 'opencode', 'opencode', FAKE, 'auto') as machine:
        machine.stage_effort()
        kit = subprocess.run([sys.executable, '-I', os.path.join(runner.KIT_DIR, 'kit.py'), '--driver',
                              machine.driver_path, '--repo', 'example/site', '--ticket', '7', '--harness', 'opencode',
                              '--model', model, '--tracker', machine.tracker, '--wait', '15'], env=machine.env,
                             capture_output=True, text=True, timeout=300)
        turns = {t['turn']: t['argv'] for t in machine.records()}
    for line in kit.stdout.splitlines():
        if not line.startswith('pass '):
            print('  kit with %s: %s' % (model, line))
    return kit.returncode == 0 and sorted(turns) == ['first', 'woken'] and \
        all(argv[argv.index('--model') + 1] == model for argv in turns.values())


for what, model in (('provider/model', M), ('provider/vendor/model', 'example/vendor/synthetic-1')):
    check('a start with a %s model reaches opencode on the start and the wake turn, unchanged' % what,
          model_reaches_both_turns(model))


def packaged_start():
    local = Path(HERE).parents[1]
    extras = json.loads((local / 'release.json').read_text())['extra_files']
    with runner.ThrowawayMachine(local / 'harnesses', 'opencode', 'opencode', FAKE, 'auto') as machine:
        driver = machine.driver_path
        runtime = Path(driver).parent
        for name in ('driver', 'schema.json', 'harnesses'):
            (runtime / name).unlink()
        for name in ('driver', 'schema.json', *extras):
            target = runtime / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(local / name, target)
        request = {'repository': 'example/site', 'ticket': 7, 'harness': 'opencode',
                   'skill': 'build-ticket', 'model': M}
        row = runtime / 'harnesses/opencode/row.json'
        approvals = Path(machine.state) / 'approvals.json'
        saved_approvals = approvals.read_bytes()
        if row.is_file():
            saved_row = row.read_bytes()
            row.write_bytes(b'{')
            code, refused = machine.driver('start', request)
            check('an unreadable packaged row refuses before starting a run',
                  code == 1 and 'not one readable JSON object' in refused.get('error', '')
                  and not machine.runs() and not machine.records() and approvals.read_bytes() == saved_approvals)
            row.write_bytes(saved_row)
        code, started = machine.driver('start', request)
        if code == 1 and started.get('error') == 'harness opencode is not one this driver runs':
            print('  packaged start: harness opencode is not one this driver runs (exit 1)')
        check('the packaged driver starts OpenCode and preserves the existing approval',
              code == 0 and bool(started.get('run')) and approvals.read_bytes() == saved_approvals)
        if code == 0 and started.get('run'):
            code, stopped = machine.driver('stop', {'run': started['run']})
            check('the packaged driver stops the OpenCode run', code == 0 and stopped.get('stopped') is True)


packaged_start()
sys.exit(1 if failures else 0)
