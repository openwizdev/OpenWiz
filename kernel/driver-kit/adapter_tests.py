import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
from unittest.mock import patch

HOSTKEY_PATH = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hostkey.py'))
_HOSTKEY_MOD = None


def alive(pid):
    try:
        with open('/proc/%d/stat' % pid) as f:
            return f.read().rpartition(')')[2].split()[0] != 'Z'
    except OSError:
        return False


def module(path, name):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read(path):
    with open(path) as f:
        return f.read()


def tracker(folder):
    path = os.path.join(folder, 'tracker.json')
    old = '<!-- openwiz:status v1 -->\nagent: builder\nstate: stopped\nharness: Fake\nmodel: m\n' \
          'skills: build-ticket@0.1.2\nstep: an earlier run\ntime: 2030-01-02T03:04:05Z\n'
    with open(path, 'w') as f:
        json.dump({'record_authors': ['Example-Bot[bot]'], 'comments': [
            {'id': 1, 'author': 'example-bot[bot]', 'updated_at': '2030-01-02T03:04:05Z', 'body': old}]}, f)
    return path


def _isolated_mode():
    return bool(sys.flags.isolated)


def _is_hostkey_cmd(argv):
    return (isinstance(argv, (list, tuple)) and len(argv) == 3 and argv[1] == '-I'
            and isinstance(argv[2], (str, os.PathLike))
            and os.path.realpath(os.fspath(argv[2])) == HOSTKEY_PATH)


def _load_hostkey():
    global _HOSTKEY_MOD
    if _HOSTKEY_MOD is None:
        with patch.dict(os.environ, clear=True):
            _HOSTKEY_MOD = module(HOSTKEY_PATH, 'openwiz_hostkey_inproc')
    return _HOSTKEY_MOD


def _run_hostkey_inproc(argv, payload, env, text=True):
    hk = _load_hostkey()
    if payload is None:
        raw = b''
    elif isinstance(payload, bytes):
        raw = payload
    else:
        raw = payload.encode('utf-8')
    run_env = {} if env is None else dict(env)
    old_native = hk.NATIVE_TLS
    old_keys = list(hk._key)
    hk._key[:] = []
    try:
        try:
            if not _isolated_mode():
                raise hk.Refused(
                    "the helper runs only in Python's isolated mode",
                    'run it as python3 -I kernel/driver-kit/hostkey.py',
                )
            if hk.OVERRIDE not in run_env:
                if any(m in sys.modules for m in hk.NATIVE_TLS):
                    raise hk.Refused(
                        'native TLS loaded before the helper cleared its environment',
                        'report it to OpenWiz',
                    )
                raise hk.Refused(
                    'OPENWIZ_HOSTKEY_TEST_ORIGIN is not set, so the in-process helper will not run',
                    'set OPENWIZ_HOSTKEY_TEST_ORIGIN to the loopback fake host',
                )
            if not isinstance(run_env[hk.OVERRIDE], str):
                raise hk.Refused(
                    'OPENWIZ_HOSTKEY_TEST_ORIGIN is not http://127.0.0.1:<port>, so the helper will not run',
                    "unset it: it is only for the kit's tests, which point it at a loopback fake host",
                )
            override = hk.test_origin(run_env)
            if not override:
                raise hk.Refused(
                    'OPENWIZ_HOSTKEY_TEST_ORIGIN is not http://127.0.0.1:<port>, so the helper will not run',
                    "unset it: it is only for the kit's tests, which point it at a loopback fake host",
                )
            hk.NATIVE_TLS = ()
            with patch.dict(os.environ, run_env, clear=True):
                out, code = hk.run(io.BytesIO(raw), run_env), 0
        except hk.Refused as e:
            out, code = {'error': e.args[0], 'next': e.args[1]}, 1
        except BaseException as e:
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            out, code = {'error': 'the key helper failed: ' + type(e).__name__, 'next': 'report it to OpenWiz'}, 1
        rendered, gated = hk.render(out, hk._key)
        code = gated or code
        stdout = rendered + '\n' if rendered else rendered
    finally:
        hk.NATIVE_TLS = old_native
        hk._key[:] = old_keys
    if text:
        return subprocess.CompletedProcess(list(argv), code, stdout, '')
    return subprocess.CompletedProcess(list(argv), code, stdout.encode('utf-8'), b'')


def call_driver(driver_mod, driver_path, cmd, request, env, module_attrs=()):
    saved_env = os.environ.copy()
    saved_argv = list(sys.argv)
    saved_stdin, saved_stdout, saved_stderr = sys.stdin, sys.stdout, sys.stderr
    real_run = driver_mod.subprocess.run
    saved_attrs = [(name, getattr(driver_mod, name)) for name, _ in module_attrs]

    fcntl = getattr(driver_mod, 'fcntl', None)
    locks = {}

    class DriverLocks:
        def __getattr__(self, name):
            return getattr(fcntl, name)

        def flock(self, fd, operation):
            if isinstance(fd, int):
                locks[fd] = os.fstat(fd)
            return fcntl.flock(fd, operation)

    def intercept_run(argv, *args, **kwargs):
        if _isolated_mode() and _is_hostkey_cmd(argv):
            run_env = os.environ if kwargs.get('env') is None else kwargs['env']
            text = bool(kwargs.get('text') or kwargs.get('universal_newlines'))
            return _run_hostkey_inproc(argv, kwargs.get('input'), run_env, text=text)
        return real_run(argv, *args, **kwargs)

    out_buf, err_buf = io.StringIO(), io.StringIO()
    stdin_text = '' if request is None else (request if isinstance(request, str) else json.dumps(request))
    try:
        os.environ.clear()
        os.environ.update(env)
        for name, value in module_attrs:
            setattr(driver_mod, name, value(env) if callable(value) else value)
        if fcntl is not None:
            driver_mod.fcntl = DriverLocks()
        driver_mod.subprocess.run = intercept_run
        sys.argv = [driver_path] if cmd is None else [driver_path, cmd]
        sys.stdin, sys.stdout, sys.stderr = io.StringIO(stdin_text), out_buf, err_buf
        try:
            driver_mod.main()
            code = 0
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        if fcntl is not None:
            driver_mod.fcntl = fcntl
        driver_mod.subprocess.run = real_run
        for name, old_value in saved_attrs:
            setattr(driver_mod, name, old_value)
        sys.argv = saved_argv
        sys.stdin, sys.stdout, sys.stderr = saved_stdin, saved_stdout, saved_stderr
        os.environ.clear()
        os.environ.update(saved_env)
        for fd, original in locks.items():
            try:
                current = os.fstat(fd)
            except OSError:
                continue
            if os.path.samestat(original, current):
                os.close(fd)
    return code, out_buf.getvalue(), err_buf.getvalue()
