#!/usr/bin/env python3
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

DEFAULT_MAX_JOBS = 8
PRIORITY_TESTS = (
    'adapters/local/test_driver.py',
    'adapters/local/test_harnesses.py',
    'adapters/boat/test_driver.py',
    'adapters/codex/test_driver.py',
)
PRIORITY_RANK = {label: index for index, label in enumerate(PRIORITY_TESTS)}


def submit_order(tests):
    return sorted(tests, key=lambda item: (PRIORITY_RANK.get(item[0], len(PRIORITY_RANK)), item[0]))


def default_jobs():
    return min(DEFAULT_MAX_JOBS, max(4, (os.cpu_count() or 1) * 2))


def positive_int(value):
    try:
        number = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError('jobs must be a positive integer') from error
    if number < 1:
        raise argparse.ArgumentTypeError('jobs must be a positive integer')
    return number


def run_test(test, root):
    try:
        result = subprocess.run(
            [sys.executable, '-I', str(test)],
            cwd=root,
            capture_output=True,
            text=True,
            errors='replace',
        )
        return result.returncode, result.stdout, result.stderr
    except OSError as error:
        return 1, '', f'{error}\n'


def write_block(stream, text):
    if not text:
        return
    stream.write(text)
    if not text.endswith('\n'):
        stream.write('\n')


def main():
    parser = argparse.ArgumentParser(
        description='Run every adapters/<name>/test_*.py in parallel, printing results in name order.'
    )
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1], help='the repository to test')
    parser.add_argument(
        '--jobs', '-j', type=positive_int, default=default_jobs(),
        help=f'maximum concurrent driver test files (default: {default_jobs()})',
    )
    args = parser.parse_args()
    root = args.root.resolve()

    entries = []
    tests = []
    for folder in sorted(p for p in root.glob('adapters/*') if p.is_dir()):
        name = folder.relative_to(root).as_posix()
        if (folder / 'driver').exists() and not (folder / 'test_driver.py').is_file():
            entries.append(('missing', f'{name} has a driver and no test_driver.py', None))
        for test in sorted(p for p in folder.glob('test_*.py') if p.is_file()):
            label = f'{name}/{test.name}'
            entries.append(('test', label, test))
            tests.append((label, test))

    failed = []
    ran = len(tests)
    if tests:
        workers = min(args.jobs, len(tests))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {label: pool.submit(run_test, test, root) for label, test in submit_order(tests)}
            for kind, label, _ in entries:
                if kind == 'missing':
                    failed.append(label)
                    continue
                returncode, stdout, stderr = futures[label].result()
                print(f'== {label}', flush=True)
                write_block(sys.stdout, stdout)
                sys.stdout.flush()
                write_block(sys.stderr, stderr)
                sys.stderr.flush()
                if returncode != 0:
                    failed.append(label)
    else:
        for kind, label, _ in entries:
            if kind == 'missing':
                failed.append(label)

    if not failed and not ran:
        failed.append('no driver test found')
    for line in failed:
        print(f'driver-tests: failed: {line}', file=sys.stderr)
    if not failed:
        print(f'driver-tests: ok ({ran} test files)')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
