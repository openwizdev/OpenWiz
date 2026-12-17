#!/usr/bin/env python3
import concurrent.futures
import contextlib
import datetime
import importlib.util
import io
import itertools
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

POLL_INTERVAL = 0.005
_RSA_CACHE = {}
_TLS_CACHE = {}
_SCRIPT_CACHE = {}
_CLI_LOCK = threading.RLock()
_RUNS = {}
_RUN_SEQ = itertools.count(1)


def start_server(server):
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": POLL_INTERVAL}, daemon=True)
    thread.start()
    return thread


def rsa_pem(bits=2048):
    pem = _RSA_CACHE.get(bits)
    if pem is None:
        pem = subprocess.run(
            ["/usr/bin/openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", f"rsa_keygen_bits:{bits}"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
        ).stdout
        _RSA_CACHE[bits] = pem
    return pem


def self_signed_tls(cn="github.com"):
    pair = _TLS_CACHE.get(cn)
    if pair is None:
        key_pem = rsa_pem(2048)
        with tempfile.TemporaryDirectory(prefix="openwiz-tls-cache-") as tmp:
            cert, key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
            key.write_bytes(key_pem)
            subprocess.run(
                ["/usr/bin/openssl", "req", "-x509", "-key", str(key), "-days", "1",
                 "-subj", f"/CN={cn}", "-out", str(cert)],
                check=True, capture_output=True,
            )
            pair = (cert.read_bytes(), key_pem)
        _TLS_CACHE[cn] = pair
    return pair


def load_script(path):
    resolved = str(Path(path).resolve())
    mod = _SCRIPT_CACHE.get(resolved)
    if mod is None:
        parent = str(Path(resolved).parent)
        if parent not in sys.path:
            sys.path.insert(0, parent)
        name = f"_openwiz_cli_{len(_SCRIPT_CACHE)}_{Path(resolved).stem.replace('-', '_')}"
        spec = importlib.util.spec_from_file_location(name, resolved)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        _SCRIPT_CACHE[resolved] = mod
    return mod


def _exit_code(code):
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    sys.stderr.write(f"{code}\n")
    return 1


def run_cli(script, argv, *, env=None, stdin=None, text=True, clock=None,
            patch_time=None, on_error=None, pass_argv=False, patch=None):
    mod, cmd = load_script(script), [str(script), *argv]
    in_bytes = (b"" if stdin is None else stdin.encode("utf-8", "surrogateescape")
                if isinstance(stdin, str) else bytes(stdin))
    in_buf, out_buf, err_buf = io.BytesIO(in_bytes), io.BytesIO(), io.BytesIO()
    in_text, out_text, err_text = (
        io.TextIOWrapper(b, encoding="utf-8", errors="surrogateescape", write_through=True)
        for b in (in_buf, out_buf, err_buf)
    )
    with _CLI_LOCK:
        old_argv, old_streams = sys.argv, (sys.stdin, sys.stdout, sys.stderr)
        old_env = dict(os.environ) if env is not None else None
        old_time, old_dt = time.time, datetime.datetime
        old_mod_dt = getattr(mod, "datetime", None)
        app_mod = getattr(mod, "app", None)
        old_app_dt = getattr(app_mod, "datetime", None) if app_mod is not None else None
        rc = 0
        try:
            sys.argv = list(cmd)
            sys.stdin, sys.stdout, sys.stderr = in_text, out_text, err_text
            if env is not None:
                os.environ.clear()
                os.environ.update(env)
            if clock is not None:
                now_fn = clock if callable(clock) else (lambda _t=float(clock): _t)

                class _FakeDatetime(datetime.datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return cls.fromtimestamp(now_fn(), tz)

                datetime.datetime, time.time = _FakeDatetime, now_fn
                if old_mod_dt is not None:
                    mod.datetime = _FakeDatetime
                if old_app_dt is not None:
                    app_mod.datetime = _FakeDatetime
            elif patch_time is not None:
                time.time = patch_time
            with (patch(mod) if patch is not None else contextlib.nullcontext()):
                try:
                    ret = mod.main(list(argv)) if pass_argv else mod.main()
                    rc = 0 if ret is None else int(ret)
                except SystemExit as exc:
                    rc = _exit_code(exc.code)
                except Exception as exc:
                    if on_error is None:
                        raise
                    try:
                        ret = on_error(mod, exc)
                        rc = 1 if ret is None else int(ret)
                    except SystemExit as exit_exc:
                        rc = _exit_code(exit_exc.code)
        finally:
            if old_app_dt is not None:
                app_mod.datetime = old_app_dt
            if old_mod_dt is not None:
                mod.datetime = old_mod_dt
            datetime.datetime, time.time = old_dt, old_time
            if old_env is not None:
                os.environ.clear()
                os.environ.update(old_env)
            sys.stdin, sys.stdout, sys.stderr = old_streams
            sys.argv = old_argv
            out_text.flush()
            err_text.flush()
            out_bytes, err_bytes = out_buf.getvalue(), err_buf.getvalue()
            for stream in (in_text, out_text, err_text):
                stream.detach()
            for buf in (in_buf, out_buf, err_buf):
                buf.close()
    out_val = out_bytes.decode("utf-8", "surrogateescape") if text else out_bytes
    err_val = err_bytes.decode("utf-8", "surrogateescape") if text else err_bytes
    return subprocess.CompletedProcess(cmd, rc, out_val, err_val)


def _iter_tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _iter_tests(item)
        else:
            yield item


def _run_one(run_id, test_id):
    cls, method = _RUNS[run_id][test_id]
    started = time.monotonic()
    buf = io.StringIO()
    runner = unittest.TextTestRunner(stream=buf, verbosity=0)
    result = runner.run(unittest.TestSuite([cls(method)]))
    failures = [(str(test), tb) for test, tb in result.failures]
    errors = [(str(test), tb) for test, tb in result.errors]
    skipped = [(str(test), reason) for test, reason in result.skipped]
    unexpected = [str(test) for test in result.unexpectedSuccesses]
    return (test_id, result.testsRun, result.wasSuccessful(), skipped, failures, errors, unexpected,
            time.monotonic() - started)


def _available_cpus():
    detected = os.cpu_count() or 1
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max" and int(period) > 0:
            detected = min(detected, max(1, int(quota) // int(period)))
    except (OSError, ValueError):
        pass
    return detected


def worker_count(task_count, workers=None):
    if workers is not None:
        return max(1, min(int(workers), task_count))
    raw = os.environ.get("OPENWIZ_TEST_WORKERS")
    if raw:
        return max(1, min(int(raw), task_count))
    return max(1, min(_available_cpus(), 8, task_count))


def run_module_parallel(module, *, verbosity=1, heavy=(), workers=None, stream=None):
    out = stream if stream is not None else sys.stderr
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    tests = list(_iter_tests(suite))
    if not tests:
        return 0, True
    heavy_rank = {name: index for index, name in enumerate(heavy)}
    ordered = sorted(
        tests,
        key=lambda t: (heavy_rank.get(t._testMethodName, len(heavy_rank)), t.id()),
    )
    cases = {}
    ids = []
    for test in ordered:
        tid = test.id()
        cases[tid] = (type(test), test._testMethodName)
        ids.append(tid)

    count = worker_count(len(ids), workers)
    if count <= 1 or "fork" not in multiprocessing.get_all_start_methods():
        res = unittest.TextTestRunner(stream=out, verbosity=verbosity).run(suite)
        return res.testsRun, res.wasSuccessful()

    started = time.monotonic()
    total_run = 0
    all_failures, all_errors, all_skipped, all_unexpected = [], [], [], []
    run_id = next(_RUN_SEQ)
    _RUNS[run_id] = cases
    try:
        ctx = multiprocessing.get_context("fork")
        with concurrent.futures.ProcessPoolExecutor(max_workers=count, mp_context=ctx) as pool:
            futures = [pool.submit(_run_one, run_id, tid) for tid in ids]
            for fut in concurrent.futures.as_completed(futures):
                tid, ran, ok, skipped, failures, errors, unexpected, _elapsed = fut.result()
                total_run += ran
                all_failures.extend(failures)
                all_errors.extend(errors)
                all_skipped.extend(skipped)
                all_unexpected.extend(unexpected)
                if verbosity >= 2:
                    status = "ok" if ok else ("ERROR" if errors else "FAIL")
                    if skipped and ok:
                        status = f"skipped {skipped[0][1]!r}"
                    out.write(f"{tid} ... {status}\n")
                else:
                    out.write("." if ok and not skipped else ("s" if ok else ("E" if errors else "F")))
                out.flush()
    finally:
        _RUNS.pop(run_id, None)
    if verbosity < 2:
        out.write("\n")
    for label, bucket in (("ERROR", all_errors), ("FAIL", all_failures)):
        for name, tb in bucket:
            out.write("=" * 70 + f"\n{label}: {name}\n" + "-" * 70 + f"\n{tb}\n")
    for name in all_unexpected:
        out.write(f"UNEXPECTED SUCCESS: {name}\n")
    elapsed = time.monotonic() - started
    out.write("-" * 70 + f"\nRan {total_run} tests in {elapsed:.3f}s\n\n")
    ok = (total_run == len(ids) and not all_failures and not all_errors and not all_unexpected)
    if ok:
        note = f" (skipped={len(all_skipped)})" if all_skipped else ""
        out.write(f"OK{note}\n")
    else:
        parts = []
        if all_failures:
            parts.append(f"failures={len(all_failures)}")
        if all_errors:
            parts.append(f"errors={len(all_errors)}")
        if all_unexpected:
            parts.append(f"unexpected successes={len(all_unexpected)}")
        if total_run != len(ids):
            parts.append(f"expected={len(ids)}, ran={total_run}")
        out.write(f"FAILED ({', '.join(parts)})\n")
    out.flush()
    return total_run, ok


def run_main(module, *, verbosity=1, heavy=()):
    if len(sys.argv) > 1 or os.environ.get("OPENWIZ_TEST_SERIAL") == "1":
        unittest.main(module=module, verbosity=verbosity)
        return
    _ran, ok = run_module_parallel(module, verbosity=verbosity, heavy=heavy)
    sys.exit(0 if ok else 1)
