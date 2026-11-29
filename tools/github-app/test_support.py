#!/usr/bin/env python3
import concurrent.futures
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
        with tempfile.TemporaryDirectory(prefix="openwiz-tls-cache-") as tmp:
            cert, key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
            subprocess.run(
                ["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", f"/CN={cn}", "-keyout", str(key), "-out", str(cert)],
                check=True, capture_output=True,
            )
            pair = (cert.read_bytes(), key.read_bytes())
        _TLS_CACHE[cn] = pair
    return pair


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
