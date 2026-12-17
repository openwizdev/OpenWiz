#!/usr/bin/env python3
import argparse
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import subprocess
import sys


RELEASE_PARTS = {
    1: ("release-proofs", "chrome", "helpers"),
    2: ("live-rig", "wizskills", "release-package", "installer", "github-app", "importer"),
    3: ("kernel-kits", "live-smoke"),
    4: ("driver-tests",),
    5: ("driver-tests",),
}
ALL_SUITES = {"lint", "rust", *(suite for suites in RELEASE_PARTS.values() for suite in suites)}
CONTROL_FILES = {"ci/paths.yml", "ci/plan_paths.py", "ci/test_plan_paths.py"}
MAP = Path(__file__).with_name("paths.yml")


def no_duplicate_patterns(pairs):
    rules = dict(pairs)
    if len(rules) != len(pairs):
        raise ValueError("duplicate path pattern")
    return rules


def changed_paths():
    # comment-ok: disabling rename detection exposes both sides of a rename to the map
    output = subprocess.check_output([
        "git", "diff", "--name-only", "-z", "--no-renames", "HEAD^1", "HEAD", "--",
    ])
    return [os.fsdecode(path) for path in output.split(b"\0") if path]


def scoped_suites(paths):
    if not paths or any(path in CONTROL_FILES or path.startswith(".github/") for path in paths):
        return ALL_SUITES
    # comment-ok: JSON syntax is valid YAML and keeps workflow planning dependency-free
    rules = json.loads(MAP.read_text(encoding="utf-8"), object_pairs_hook=no_duplicate_patterns)
    if not isinstance(rules, dict) or any(
        not pattern or not isinstance(suites, list) or
        any(not isinstance(suite, str) or suite not in ALL_SUITES for suite in suites)
        for pattern, suites in rules.items()
    ):
        raise ValueError("invalid suite map")

    selected = set()
    for path in paths:
        matches = [suites for pattern, suites in rules.items() if fnmatchcase(path, pattern)]
        if not matches:
            return ALL_SUITES
        selected.update(suite for suites in matches for suite in suites)
    return selected


def make_plan(event, branch, paths):
    cache_only = event == "push" and branch == "main"
    suites = ALL_SUITES
    if event == "pull_request" and (branch == "main" or branch.startswith("build/")):
        try:
            suites = scoped_suites(paths or changed_paths())
        except (OSError, ValueError, subprocess.CalledProcessError):
            print("plan: could not read the diff or path map; running all suites", file=sys.stderr)
    return {
        "lint": "lint" in suites,
        "rust": "rust" in suites,
        "parts": [2] if cache_only else [
            part for part, names in RELEASE_PARTS.items() if suites.intersection(names)
        ],
        "suites": [] if cache_only else sorted(suites - {"lint", "rust"}),
        "cache_only": cache_only,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("event")
    parser.add_argument("branch")
    parser.add_argument("paths", nargs="*", help="sample diff; defaults to HEAD^1..HEAD")
    args = parser.parse_args()
    print(json.dumps(make_plan(args.event, args.branch, args.paths)))


if __name__ == "__main__":
    main()
