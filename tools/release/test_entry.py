#!/usr/bin/env python3
import atexit
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest

sys.dont_write_bytecode = True
_RELEASE_DIR = str(Path(__file__).resolve().parent)
if sys.path[:1] != [_RELEASE_DIR]:
    sys.path.insert(0, _RELEASE_DIR)
import test as base
from check import Refused
from scans import historical_text

OLD = "# Changelog\n\n## 0.0.98 · 2026-01-01\n\nContext: Earlier public entry.  \n"
ENTRY = """## 0.0.99 · 2026-01-02

Fixture-tested: You can preview an export.

- Fixture-tested: You can save a preview.
- Fixture-tested: You can cancel a preview.

Fixture-tested: Synthetic export fixtures pass; live export remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.99)
"""
CHANGELOG = "# Changelog\n\n" + ENTRY + "\n" + OLD.removeprefix("# Changelog\n\n")
ROADMAP = """# OpenWiz roadmap

What is being built now, and what comes next.

## Now

- **0.0.99**, built: You can preview an export.

## Next

- **0.0.100**, being grilled: You can compare exports.
"""


FILTERS = [
    '{number, body, milestone: (.milestone | {number, title}), pull: (.pull_request != null), '
    'sub_issues: .sub_issues_summary.total}',
    '.[] | {number, title, description, html_url}',
    '.[] | select(.pull_request == null) | {number, state, state_reason, '
    'sub_issues: .sub_issues_summary.total, html_url}',
    '.[].ref',
    '{number, state, state_reason, pull: (.pull_request != null), html_url}',
]

_GH_RENDER_SRC = '''
def _render_entry_gh(expr, data):
    if expr not in FILTERS:
        return None
    issue, milestones, issues, refs, ticket = FILTERS
    rows = [data] if expr in (issue, ticket) else data
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return None
    if expr == refs:
        return [r["ref"] for r in rows] if all(isinstance(r.get("ref"), str) for r in rows) else None
    pick = lambda r, *ks: {k: r.get(k) for k in ks}
    out = []
    try:
        for r in rows:
            pull = r.get("pull_request") is not None
            if expr == milestones:
                item = pick(r, "number", "title", "description", "html_url")
            elif expr == ticket:
                item = dict(pick(r, "number", "state", "state_reason"), pull=pull, html_url=r.get("html_url"))
            else:
                s = r.get("sub_issues_summary")
                total = None if s is None else s.get("total")
                if expr == issues:
                    if pull:
                        continue
                    item = dict(pick(r, "number", "state", "state_reason"), sub_issues=total, html_url=r.get("html_url"))
                else:
                    m = r.get("milestone")
                    item = dict(pick(r, "number", "body"), milestone=pick({} if m is None else m, "number", "title"),
                                pull=pull, sub_issues=total)
            out.append(json.dumps(item, ensure_ascii=False, separators=(",", ":")))
    except AttributeError:
        return None
    return out
'''
_GH_NS = {"json": json, "FILTERS": FILTERS}
exec(_GH_RENDER_SRC, _GH_NS)
_render_entry_gh = _GH_NS["_render_entry_gh"]

_ENTRY_GH_SCRIPT = (
    f'#!{sys.executable} -I\nFILTERS = {FILTERS!r}\nimport json, os, sys\n' + _GH_RENDER_SRC + '''
args = sys.argv[1:]
if os.environ.get("RELEASE_CALLS"):
    with open(os.environ["RELEASE_CALLS"], "a") as f:
        f.write(json.dumps({"tool":"gh","args":args,"cwd":os.getcwd()})+"\\n")
if os.environ.get("FAIL_GH"): sys.exit(94)
assert args[0] == "api" and not any(x in args for x in ("--method", "-X", "-f", "-F")), args
path = next(x for x in args if x.startswith("repos/"))
world = json.loads(open(os.environ["ENTRY_WORLD"]).read())
if path not in world:
    print("unexpected fixture read: "+path, file=sys.stderr); sys.exit(95)
expr = args[args.index("--jq")+1]
lines = _render_entry_gh(expr, world[path])
if lines is None:
    import subprocess
    sys.exit(subprocess.run(["/usr/bin/jq", "-cr", expr], input=json.dumps(world[path]), text=True).returncode)
for line in lines: print(line)
''')
_ENTRY_GH_SHA = hashlib.sha256(_ENTRY_GH_SCRIPT.encode()).digest()
_ROADMAP_SHA = hashlib.sha256((base.ROOT / "tools/roadmap/roadmap.py").read_bytes()).digest()
_ENTRY_LOCK, _ENTRY_TEMPLATE = threading.Lock(), None
_SOURCE_LOCK, _SOURCE_TEMPLATE = threading.Lock(), None
_GIT_ENV = dict(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                GIT_AUTHOR_NAME="Synthetic", GIT_COMMITTER_NAME="Synthetic",
                GIT_AUTHOR_EMAIL="123+fixture@users.noreply.github.com",
                GIT_COMMITTER_EMAIL="123+fixture@users.noreply.github.com")


def _inproc_entry_gh(cmd, kwargs):
    env, args = kwargs.get("env", os.environ), cmd[1:]
    cwd = str(Path(kwargs.get("cwd") or ".").resolve())
    as_text = bool(kwargs.get("text") or kwargs.get("encoding"))
    done = lambda rc, out="", err="": subprocess.CompletedProcess(
        cmd, rc, out if as_text else out.encode(), err if as_text else err.encode())
    if env.get("RELEASE_CALLS"):
        with open(env["RELEASE_CALLS"], "a") as f:
            f.write(json.dumps({"tool": "gh", "args": args, "cwd": cwd}) + "\n")
    if env.get("FAIL_GH"):
        return done(94)
    assert args[0] == "api" and not any(x in args for x in ("--method", "-X", "-f", "-F")), args
    path = next(x for x in args if x.startswith("repos/"))
    world = json.loads(Path(env["ENTRY_WORLD"]).read_text())
    if path not in world:
        return done(95, err="unexpected fixture read: " + path + "\n")
    expr = args[args.index("--jq") + 1]
    lines = _render_entry_gh(expr, world[path])
    if lines is None:
        raw = json.dumps(world[path])
        return base._REAL_RUN(["/usr/bin/jq", "-cr", expr], input=raw if as_text else raw.encode(),
                              capture_output=True, text=as_text, timeout=kwargs.get("timeout"))
    return done(0, "\n".join(lines) + ("\n" if lines else ""))


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _inproc_roadmap(roadmap_mod, cmd, kwargs):
    env, cwd, as_text = os.environ.copy(), os.getcwd(), bool(kwargs.get("text") or kwargs.get("encoding"))
    try:
        if "env" in kwargs:
            os.environ.clear(); os.environ.update(kwargs["env"])
        if kwargs.get("cwd"):
            os.chdir(kwargs["cwd"])
        rc, out, err = base._capture(lambda: roadmap_mod.main(cmd[2:]))
        return subprocess.CompletedProcess(cmd, rc, out if as_text else out.encode(), err if as_text else err.encode())
    finally:
        os.chdir(cwd); os.environ.clear(); os.environ.update(env)


def _worker_entry_check():
    import check, entry
    sys.argv = sys.argv[1:]
    here = Path(sys.argv[0]).parent
    check.__file__, entry.__file__ = str(here / "check.py"), str(here / "entry.py")
    policy, roadmap_path = here.parent / "privacy-check/check.py", here.parent / "roadmap/roadmap.py"
    privacy, roadmap_mod = _load_module("entry_privacy", policy), _load_module("entry_roadmap", roadmap_path)
    policy_prefix, roadmap_prefix = [sys.executable, str(policy)], [sys.executable, str(roadmap_path)]

    def dispatch(args, *pos, **kwargs):
        if not pos and isinstance(args, list):
            if args[:1] == ["gh"]:
                return _inproc_entry_gh(args, kwargs)
            if args[:2] == roadmap_prefix:
                return _inproc_roadmap(roadmap_mod, args, kwargs)
            if args[:2] == policy_prefix and privacy.SOURCE_VERSION and privacy.source_version() == privacy.SOURCE_VERSION:
                return base._privacy_run(privacy, args, kwargs)
            if args[:1] == ["git"]:
                return base._fast_git(args, kwargs)
        return base._REAL_RUN(args, *pos, **kwargs)

    subprocess.run = dispatch
    sys.exit(check.main())


def _can_use_entry_worker(cmd, env, root, cli):
    if not base._stock_check(cmd, None, env) or not env.get("ENTRY_WORLD"):
        return False
    gh, roadmap_path = root / "bin/gh", cli.parent.parent / "roadmap/roadmap.py"
    try:
        return (os.access(gh, os.X_OK) and hashlib.sha256(gh.read_bytes()).digest() == _ENTRY_GH_SHA
                and hashlib.sha256(roadmap_path.read_bytes()).digest() == _ROADMAP_SHA)
    except OSError:
        return False


def _run_entry_check(cmd, env, root, cli):
    args = [str(a) for a in cmd]
    if _can_use_entry_worker(args, env, root, cli):
        result = base.worker_run([sys.executable, "-c", "import test_entry; test_entry._worker_entry_check()", *args[1:]], env)
        result.args = args
        return result
    return subprocess.run(args, env=env, capture_output=True, text=True)


def _worker_entry_cli():
    import entry
    sys.argv = ["entry.py", *sys.argv[1:]]
    subprocess.run = lambda args, *pos, **kw: (
        _inproc_entry_gh(args, kw) if not pos and isinstance(args, list) and args[:1] == ["gh"]
        else base._REAL_RUN(args, *pos, **kw))
    try:
        sys.exit(entry.main())
    except entry.Refused as error:
        print(error, file=sys.stderr); sys.exit(1)


def _run_entry_cli(args, env, bin_dir):
    cli_args, gh = [str(a) for a in args], bin_dir / "gh"
    full = [sys.executable, "-I", str(Path(__file__).resolve().parent / "entry.py"), *cli_args]
    if (sys.platform.startswith("linux") and env.get("PYTHONPATH") == os.environ.get("PYTHONPATH")
            and env["PATH"].split(os.pathsep)[0] == str(bin_dir) and env.get("ENTRY_WORLD")
            and os.access(gh, os.X_OK) and hashlib.sha256(gh.read_bytes()).digest() == _ENTRY_GH_SHA):
        result = base.worker_run([sys.executable, "-c", "import test_entry; test_entry._worker_entry_cli()", *cli_args], env)
        result.args = full
        return result
    return subprocess.run(full, env=env, capture_output=True, text=True)


def _entry_template():
    global _ENTRY_TEMPLATE
    if _ENTRY_TEMPLATE is None:
        with _ENTRY_LOCK:
            if _ENTRY_TEMPLATE is None:
                case = EntryCheck("test_exact_entry_and_public_roadmap")
                try:
                    case._seed_entry()
                    for repo in (case.public, case.repo): case.git(repo, "gc", "--quiet")
                    tpl = {"tmp": case.tmp, "root": case.root, "base": case.base,
                           "world_json": json.dumps(case.world), "plan_json": json.dumps(case.data)}
                except BaseException:
                    case.doCleanups(); raise
                atexit.register(tpl["tmp"].cleanup)
                _ENTRY_TEMPLATE = tpl
    return _ENTRY_TEMPLATE


def _source_template():
    global _SOURCE_TEMPLATE
    if _SOURCE_TEMPLATE is None:
        with _SOURCE_LOCK:
            if _SOURCE_TEMPLATE is None:
                case = SourceCheck("test_versioned_line_passes")
                try:
                    case._seed_source(); case.git("gc", "--quiet")
                    tpl = {"tmp": case.tmp, "root": case.root, "base": case.base}
                except BaseException:
                    case.doCleanups(); raise
                atexit.register(tpl["tmp"].cleanup)
                _SOURCE_TEMPLATE = tpl
    return _SOURCE_TEMPLATE


class EntryCheck(base.ReleaseCheck):
    def _seed_entry(self):
        super().setUp()
        (self.public / "CHANGELOG.md").write_text(OLD)
        self.commit(self.public)
        self.base = self.git(self.public, "rev-parse", "HEAD").stdout.strip()
        self.world = {
            "repos/{owner}/{repo}/milestones?state=all&per_page=100": [
                {"number": 99, "title": "0.0.99", "description":
                 "You can preview an export.\nDone when the owner checks an export.",
                 "html_url": "https://github.com/example-owner/example-repo/milestone/99"},
                {"number": 100, "title": "0.0.100", "description":
                 "You can compare exports.\nDone when the owner compares exports.",
                 "html_url": "https://github.com/example-owner/example-repo/milestone/100"}],
            "repos/{owner}/{repo}/git/matching-refs/heads/release-": [
                {"ref": "refs/heads/release-0.0.99"}],
            "repos/example-owner/example-release/git/matching-refs/tags/v": [],
            "repos/{owner}/{repo}/issues?milestone=99&state=all&per_page=100": [],
            "repos/{owner}/{repo}/issues?milestone=100&state=all&per_page=100": [],
        }
        self.issue(4100, body="## Changelog headline\n\nFixture-tested: You can preview an export.\n",
                   sub_issues=3)
        for number, sentence, version in (
            (4101, "Fixture-tested: You can save a preview.", "0.0.99"),
            (4102, "Fixture-tested: You can cancel a preview.", "0.0.99"),
            (4103, "Fixture-tested: You can compare exports.", "0.0.100")):
            self.issue(number, version=version)
            p = self.repo / f"changes/{number}.md"
            p.parent.mkdir(exist_ok=True)
            p.write_text(f"kind: added\n\n{sentence}\n")
        self.commit(self.repo)
        self.world_path = self.root / "world.json"
        self.save_world()
        self.env["ENTRY_WORLD"] = str(self.world_path)
        (self.bin / "gh").write_text(_ENTRY_GH_SCRIPT)
        self.replan()
        self.approve()

    def setUp(self):
        if base._active_cli() != base._DEFAULT_CLI:
            return self._seed_entry()
        tpl = _entry_template()
        self.tmp = tempfile.TemporaryDirectory(prefix="release-entry-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copytree(tpl["root"], self.root, symlinks=True, dirs_exist_ok=True)
        (self.repo, self.public, self.stage, self.evidence, self.bin, self.literals, self.plan, self.cli,
         self.world_path) = [self.root / p for p in ("source", "public", "staging", "evidence", "bin",
                             "named-terms.txt", "plan.json", "fixture-tools/release/release", "world.json")]
        self.base, self.data, self.world = tpl["base"], json.loads(tpl["plan_json"]), json.loads(tpl["world_json"])
        self.env = dict(os.environ, **_GIT_ENV, PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        RELEASE_CALLS=str(self.root / "calls.jsonl"), ENTRY_WORLD=str(self.world_path))

    def check(self, version=base.VERSION, literals="fixture", **env):
        inputs = [] if literals is None else ["--literals", self.literals if literals == "fixture" else literals]
        cmd = [sys.executable, self.cli, "check", version, "--repo", self.repo,
               "--plan", self.plan, "--staging", self.stage, "--evidence", self.evidence, *inputs]
        return _run_entry_check(cmd, dict(self.env, **env), self.root, self.cli)

    def test_gh_filters_match_jq(self):
        self.assertEqual((self.bin / "gh").read_text().splitlines()[0], f"#!{sys.executable} -I")
        issue = dict(number=7, body="é ' \n", milestone={"title": "v"}, sub_issues_summary={"total": 0})
        for expr, data in zip(FILTERS + ["length", FILTERS[3], FILTERS[1], "error"],
                              [issue, [issue], [issue, {"pull_request": {}}], [{"ref": "a b"}],
                               issue, [issue], [], {"one": issue}, "synthetic"]):
            path = "repos/example/data"
            self.world[path] = data
            self.save_world()
            actual = subprocess.run([self.bin / "gh", "api", path, "--jq", expr],
                                    env=self.env, capture_output=True, timeout=5)
            expected = subprocess.run(["/usr/bin/jq", "-cr", expr], input=json.dumps(data).encode(),
                                      capture_output=True, timeout=5)
            self.assertEqual((actual.returncode, actual.stdout), (expected.returncode, expected.stdout))

    def issue(self, number, version="0.0.99", body="", sub_issues=0):
        self.world[f"repos/{{owner}}/{{repo}}/issues/{number}"] = {
            "number": number, "body": body, "milestone": {"number": 99, "title": version},
            "sub_issues_summary": {"total": sub_issues}}

    def save_world(self):
        self.world_path.write_text(json.dumps(self.world))

    def approve(self, changelog=CHANGELOG, roadmap=ROADMAP):
        self.data["files"] = [f for f in self.data["files"] if not f["path"].startswith("changes/")]
        self.data["claim_reviews"] = [f for f in self.data["claim_reviews"] if not f["path"].startswith("changes/")]
        for file in sorted((self.repo/"changes").glob("*.md")):
            path = file.relative_to(self.repo).as_posix()
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            self.data["files"].append({"path":path,"source":path,"sha256":digest})
            self.data["claim_reviews"].append({"path":path,"sha256":digest,"claims":[
                {"text":line,"status":"fixture-tested" if line.startswith("Fixture-tested:") else "context",
                 "evidence":"docs/evidence/check.md#fixture"} for line in file.read_text().splitlines() if line]})
        self.data["entry"] = {"spec": 4100, "date": "2026-01-02", "tested":
            "Fixture-tested: Synthetic export fixtures pass; live export remains unverified."}
        for path, text in (("CHANGELOG.md", changelog), ("ROADMAP.md", roadmap)):
            self.data["files"] = [f for f in self.data["files"] if f["path"] != path]
            self.data["claim_reviews"] = [r for r in self.data["claim_reviews"] if r["path"] != path]
            digest = hashlib.sha256(text.encode()).hexdigest()
            self.data["files"].append({"path": path, "source": "generated/"+path, "sha256": digest})
            block = ""
            if path == "CHANGELOG.md":
                block = text[text.index("Fixture-tested:"):text.index("\n\n[Full release on GitHub]")]
            claims = ([{"text": block, "status": "fixture-tested", "evidence":
                        "docs/evidence/check.md#fixture"}] if block else [])
            claims += [
                {"text": line, "status": "context",
                 "evidence": "docs/evidence/check.md#fixture"}
                for line in text.splitlines() if line.strip() and not line.startswith("#") and line not in block]
            self.data["claim_reviews"].append({"path": path, "sha256": digest, "claims": claims})
        self.save_plan()

    def test_exact_entry_and_public_roadmap(self):
        for name in ("home", "tmp"):
            (self.root / name).mkdir()
        self.env.update(HOME=str(self.root / "home"), TMPDIR=str(self.root / "tmp"))

        def snapshot():
            return {p.relative_to(self.root).as_posix():
                    ("file", hashlib.sha256(p.read_bytes()).hexdigest()) if p.is_file() else ("directory",)
                    for p in self.root.rglob("*")
                    if not p.is_relative_to(self.stage) and not p.is_relative_to(self.evidence)
                    and p != self.root / "calls.jsonl"}

        before = {p: self.git(p, "rev-parse", "HEAD").stdout for p in (self.repo, self.public)}
        files_before = snapshot()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual(snapshot(), files_before, "release check wrote outside staging and evidence")
        export = self.stage / "export"
        self.assertEqual((export / "CHANGELOG.md").read_text(), CHANGELOG)
        self.assertEqual((export / "ROADMAP.md").read_text(), ROADMAP)
        report = json.loads((self.evidence / "report.json").read_text())
        md = (self.evidence / "report.md").read_text()
        self.assertIn(ENTRY, md)
        self.assertIn(ROADMAP, md)
        for path in ("CHANGELOG.md", "ROADMAP.md"):
            row = next(f for f in report["files"] if f["path"] == path)
            self.assertEqual(row["sha256"], hashlib.sha256((export / path).read_bytes()).hexdigest())
            self.assertIn(row["sha256"], md)
        for repo, head in before.items():
            self.assertEqual(self.git(repo, "rev-parse", "HEAD").stdout, head)
            self.assertEqual(self.git(repo, "status", "--porcelain").stdout, "")
        calls = [json.loads(line) for line in (self.root / "calls.jsonl").read_text().splitlines()]
        self.assertTrue(any(c["tool"] == "gh" for c in calls))
        self.assertFalse(any(c["tool"] == "git" and any(a in c["args"] for a in ("push", "tag", "fetch"))
                             for c in calls))

    def test_changelog_lines_use_numeric_ticket_order(self):
        for number, sentence in (
            (9, "Fixture-tested: You can inspect a preview."),
            (10, "Fixture-tested: You can reopen a preview.")):
            self.issue(number)
            (self.repo / f"changes/{number}.md").write_text(f"kind: added\n\n{sentence}\n")
        self.commit(self.repo)
        self.save_world()
        expected = CHANGELOG.replace(
            "- Fixture-tested: You can save a preview.\n",
            "- Fixture-tested: You can inspect a preview.\n"
            "- Fixture-tested: You can reopen a preview.\n"
            "- Fixture-tested: You can save a preview.\n")
        self.approve(changelog=expected)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual((self.stage / "export/CHANGELOG.md").read_text(), expected)

    def test_historical_scan_refuses_heading_date_different_from_plan(self):
        check = SimpleNamespace(
            args=SimpleNamespace(version=base.VERSION), plan=self.data,
            texts={"CHANGELOG.md": CHANGELOG}, used_exceptions=set(), report={})
        historical_text(check)
        check.texts["CHANGELOG.md"] = CHANGELOG.replace(
            "## 0.0.99 · 2026-01-02", "## 0.0.99 · 2026-01-03")
        with self.assertRaisesRegex(Refused, "0.0.1-R2: release needs exactly one approved dated entry"):
            historical_text(check)

    def test_sixth_line_refused_by_name(self):
        for number in (4104, 4105, 4106, 4107):
            self.issue(number)
            (self.repo / f"changes/{number}.md").write_text(
                f"kind: fixed\n\nFixture-tested: Preview case {number} passes.\n")
        self.commit(self.repo)
        self.save_world()
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout+result.stderr)
        self.assertIn("more than five changelog lines", result.stderr)
        report = json.loads((self.evidence / "report.json").read_text())
        self.assertEqual(report["status"], "fail")
        reason = next(c["reason"] for c in report["checks"] if c["status"] == "fail")
        for number in (4101, 4102, 4104, 4105, 4106, 4107):
            self.assertIn(f"changes/{number}.md", result.stderr)
            self.assertIn(f"changes/{number}.md", reason)

    def test_five_lines_pass(self):
        extra = ""
        for number in (4104, 4105, 4106):
            self.issue(number)
            line = f"Fixture-tested: Preview case {number} passes."
            (self.repo / f"changes/{number}.md").write_text(f"kind: fixed\n\n{line}\n")
            extra += f"- {line}\n"
        self.commit(self.repo)
        self.save_world()
        expected = CHANGELOG.replace("- Fixture-tested: You can cancel a preview.\n",
                                    "- Fixture-tested: You can cancel a preview.\n"+extra)
        self.approve(changelog=expected)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual((self.stage / "export/CHANGELOG.md").read_text(), expected)

    def publish_base(self, old):
        (self.public / "CHANGELOG.md").write_bytes(old.encode("utf-8"))
        self.commit(self.public)
        self.base = self.git(self.public, "rev-parse", "HEAD").stdout.strip()
        self.data["public_base"] = self.base
        at = old.index("## ")
        return old[:at]+ENTRY+"\n"+old[at:]

    def test_published_entries_preserved(self):
        old = "# Changelog\r\n\r\n## [0.0.98] - 2026-01-01\r\n\r\nContext: Earlier public entry.  \r\n"
        expected = self.publish_base(old)
        self.approve(changelog=expected)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        actual = (self.stage / "export/CHANGELOG.md").read_bytes()
        self.assertEqual(actual, expected.encode())
        self.assertTrue(actual.endswith(old[old.index("## "):].encode()))

    def test_existing_version_refused(self):
        expected = self.publish_base(OLD.replace("0.0.98", "0.0.99"))
        self.approve(changelog=expected)
        self.refused("version already published")

    def test_existing_bracketed_version_refused(self):
        old = OLD.replace("0.0.98 ·", "[0.0.99] -")
        expected = self.publish_base(old)
        self.approve(changelog=expected)
        self.refused("version already published")

    def test_older_version_refused(self):
        expected = self.publish_base(OLD.replace("0.0.98", "0.0.100"))
        self.approve(changelog=expected)
        self.refused("version must be newer")

    def test_generated_hash_mismatch_refused(self):
        for mismatched in ("CHANGELOG.md", "ROADMAP.md"):
            with self.subTest(mismatched=mismatched):
                self.outputs_clear()
                self.approve()
                next(f for f in self.data["files"] if f["path"] == mismatched)["sha256"] = "0"*64
                self.save_plan()
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stdout+result.stderr)
                self.assertIn("allowlisted source hash differs", result.stderr)
                report = json.loads((self.evidence / "report.json").read_text())
                self.assertEqual(report["status"], "fail")
                self.assertEqual(report["checks"][-1]["id"], "stage")
                self.assertEqual(report["checks"][-1]["status"], "fail")
                md = (self.evidence / "report.md").read_text()
                for path, expected in (("CHANGELOG.md", CHANGELOG), ("ROADMAP.md", ROADMAP)):
                    saved = self.stage / "generated" / path
                    self.assertTrue(saved.is_file(), f"missing generated bytes: {path}")
                    self.assertEqual(saved.read_bytes(), expected.encode("utf-8"))
                    digest = hashlib.sha256(expected.encode("utf-8")).hexdigest()
                    self.assertIn(f"{digest}  generated/{path}", md)
                    if path == mismatched:
                        self.assertIn(path, result.stderr)
                        self.assertIn(digest, result.stderr)
                        self.assertIn(digest, report["checks"][-1]["reason"])
                for repo in (self.repo, self.public):
                    self.assertEqual(self.git(repo, "status", "--porcelain").stdout, "")

    def test_stale_generated_claim_review_refused(self):
        next(r for r in self.data["claim_reviews"] if r["path"] == "ROADMAP.md")["sha256"] = "0"*64
        self.save_plan()
        self.refused("claim review is stale")

    def test_generated_private_text_refused(self):
        for bad, rule in (("Fixture-tested: You can read /private/fixture-notes.", None),
                          ('Fixture-tested: Ja' + 'ke: "synthetic decision" was recorded.', "T2")):
            with self.subTest(rule=rule):
                self.outputs_clear()
                self.world["repos/{owner}/{repo}/issues/4100"]["body"] = "## Changelog headline\n\n"+bad+"\n"
                self.save_world()
                self.approve(changelog=CHANGELOG.replace("Fixture-tested: You can preview an export.", bad))
                self.refused("privacy")
                if rule:
                    self.assertIn(rule,(self.evidence/"staged-privacy.log").read_text())

    def test_bad_inputs_fail_closed(self):
        original_world = json.loads(json.dumps(self.world))
        original_data = json.loads(json.dumps(self.data))
        cases = [
            ("bad date", lambda: self.data["entry"].update(date="2026-02-30"), "plan"),
            ("short date", lambda: self.data["entry"].update(date="2026-1-2"), "date must be ISO"),
            ("spec boolean", lambda: self.data["entry"].update(spec=True), "invalid spec"),
            ("extra field", lambda: self.data["entry"].update(headline="Guess."), "unexpected manifest shape"),
            ("newline tested", lambda: self.data["entry"].update(tested="Tested.\nUnverified."), "one public sentence"),
            ("missing tested", lambda: self.data["entry"].pop("tested"), "unexpected manifest shape"),
            ("wrong milestone", lambda: self.world["repos/{owner}/{repo}/issues/4100"]["milestone"].update(title="0.0.100"), "spec milestone/version"),
            ("missing milestone", lambda: self.world["repos/{owner}/{repo}/issues/4101"].update(milestone=None), "no version milestone"),
            ("infra milestone", lambda: self.world["repos/{owner}/{repo}/issues/4101"]["milestone"].update(title="Infra"), "no version milestone"),
            ("not a spec", lambda: self.world["repos/{owner}/{repo}/issues/4100"]["sub_issues_summary"].update(total=0), "not a parent spec"),
            ("wrong issue", lambda: self.world["repos/{owner}/{repo}/issues/4101"].update(number=4102), "invalid issue metadata"),
            ("pull request", lambda: self.world["repos/{owner}/{repo}/issues/4101"].update(pull_request={}), "invalid issue metadata"),
            ("missing headline", lambda: self.world["repos/{owner}/{repo}/issues/4100"].update(body="## Solution\n\nSomething."), "one Changelog headline"),
            ("doubled headline", lambda: self.world["repos/{owner}/{repo}/issues/4100"].update(body="## Changelog headline\n\nFirst.\n\n## Changelog headline\n\nSecond."), "one Changelog headline"),
            ("fenced headline", lambda: self.world["repos/{owner}/{repo}/issues/4100"].update(body="```md\n## Changelog headline\n\nNot the headline.\n```"), "one Changelog headline"),
            ("roadmap refused", lambda: self.world["repos/{owner}/{repo}/milestones?state=all&per_page=100"][0].update(description="You can read /private/notes.\nDone when ready."), "failed (exit 1)"),
            ("roadmap incomplete", lambda: self.world["repos/{owner}/{repo}/milestones?state=all&per_page=100"][0].update(description="You can preview an export."), "failed (exit 3)"),
        ]
        for name, change, reason in cases:
            with self.subTest(name=name):
                self.outputs_clear()
                self.world = json.loads(json.dumps(original_world))
                self.data = json.loads(json.dumps(original_data))
                change()
                self.save_world()
                self.save_plan()
                self.refused(reason)

    def test_duplicate_metadata_refused(self):
        text = self.plan.read_text().replace('"date": "2026-01-02"',
                                             '"date": "2026-01-02", "date": "2026-01-03"')
        self.plan.write_text(text)
        self.refused("duplicate manifest key")

    def test_malformed_change_refused(self):
        original = (self.repo / "changes/4101.md").read_text()
        for bad in ("kind: improved\n\nAn export.\n", "kind: fixed\n\nAn export.\nExtra.\n",
                    "kind: fixed\nversion: 0.0.99\n\nAn export.\n", "kind: fixed\n\nAn export\n",
                    "kind: fixed\n\n- An export.\n", original.rstrip("\n")):
            with self.subTest(bad=bad):
                self.outputs_clear()
                (self.repo / "changes/4101.md").write_text(bad)
                self.commit(self.repo)
                self.refused("changes/4101.md")

    def test_failed_github_read_refused(self):
        self.refused("gh api failed", FAIL_GH="1")

    def test_first_entry_without_published_changelog(self):
        (self.public / "CHANGELOG.md").unlink()
        self.commit(self.public)
        self.data["public_base"] = self.git(self.public, "rev-parse", "HEAD").stdout.strip()
        expected = "# Changelog\n\n"+ENTRY
        self.approve(changelog=expected)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual((self.stage / "export/CHANGELOG.md").read_text(), expected)

    def test_first_entry_after_bare_changelog_title(self):
        for ending in ("", "\n", "\r\n", "\n\n", "\r\n\r\n"):
            with self.subTest(ending=repr(ending)):
                self.outputs_clear()
                (self.public / "CHANGELOG.md").write_bytes(("# Changelog"+ending).encode())
                self.commit(self.public)
                self.data["public_base"] = self.git(self.public, "rev-parse", "HEAD").stdout.strip()
                expected = "# Changelog\n\n"+ENTRY
                self.approve(changelog=expected)
                result = self.check()
                self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertEqual((self.stage / "export/CHANGELOG.md").read_bytes(), expected.encode())

    def test_missing_generated_allowlist_refused(self):
        self.data["files"] = [f for f in self.data["files"] if f["path"] != "ROADMAP.md"]
        self.save_plan()
        self.refused("generated ROADMAP.md needs its approved allowlist row")

    def test_markdown_heading_variants_refused(self):
        for prefix in ("##\t", "  ## ", "##  "):
            with self.subTest(prefix=prefix):
                self.outputs_clear()
                old = OLD.replace("## 0.0.98", prefix+"0.0.99")
                (self.public / "CHANGELOG.md").write_text(old)
                self.commit(self.public)
                self.data["public_base"] = self.git(self.public, "rev-parse", "HEAD").stdout.strip()
                self.approve(changelog=old+ENTRY)
                self.refused("version already published")

    def test_unicode_line_separators_refused(self):
        for separator in ("\x85", "\u2028", "\u2029"):
            with self.subTest(separator=repr(separator)):
                self.outputs_clear()
                tested = "Fixture-tested: Synthetic export fixtures pass."+separator+"Unverified: Live export remains unverified."
                self.approve(changelog=CHANGELOG.replace(
                    "Fixture-tested: Synthetic export fixtures pass; live export remains unverified.", tested))
                self.data["entry"]["tested"] = tested
                self.save_plan()
                self.refused("tested/unproven line must be one public sentence")

    def test_unrecognized_published_history_refused(self):
        old = "# Changelog\n\n0.0.99\n------\n\nContext: Earlier public entry.\n"
        (self.public / "CHANGELOG.md").write_text(old)
        self.commit(self.public)
        self.data["public_base"] = self.git(self.public, "rev-parse", "HEAD").stdout.strip()
        self.approve(changelog=old+ENTRY)
        self.refused("unrecognized published changelog")

    def test_setext_preamble_before_version_heading_refused(self):
        for underline, newline in (("------", "\n"), ("======", "\n"),
                                   ("   --- \t", "\n"), ("  ===\t", "\r\n")):
            with self.subTest(underline=underline, newline=repr(newline)):
                self.outputs_clear()
                old = ("# Changelog\n\n0.0.99\n"+underline+"\n\n"
                       + OLD.removeprefix("# Changelog\n\n")).replace("\n", newline)
                expected = self.publish_base(old)
                self.approve(changelog=expected)
                self.refused("unrecognized published changelog")

    def test_preamble_horizontal_rule_preserved(self):
        old = OLD.replace("# Changelog\n\n", "# Changelog\n\n---\n\n")
        expected = self.publish_base(old)
        self.approve(changelog=expected)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual((self.stage / "export/CHANGELOG.md").read_bytes(), expected.encode())


    def prepare(self, version, specs, lines, milestones, published):
        for path in (self.repo/"changes").glob("*.md"):
            path.unlink()
        for number, kind, milestone in lines:
            title = next(t for t, n in milestones if n == milestone)
            self.world[f"repos/{{owner}}/{{repo}}/issues/{number}"] = {
                "number": number, "body": "", "milestone": {"number": milestone, "title": title},
                "sub_issues_summary": {"total": 0}}
            (self.repo/f"changes/{number}.md").write_text(
                f"kind: {kind}\n\nFixture-tested: Synthetic case {number} passes.\n")
        for number, milestone, headline in specs:
            title = next(t for t, n in milestones if n == milestone)
            self.world[f"repos/{{owner}}/{{repo}}/issues/{number}"] = {
                "number": number, "body": f"## Changelog headline\n\n{headline}\n",
                "milestone": {"number": milestone, "title": title}, "sub_issues_summary": {"total": 2}}
        word = dict(zip(("0.0.6", "0.0.7", "0.0.8", "0.0.9", "0.0.10", "0.0.11", "0.0.12", "0.0.13"),
                        ("six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen")))
        self.world["repos/{owner}/{repo}/milestones?state=all&per_page=100"] = [
            {"number": n, "title": t, "description":
             f"You can view synthetic set {word[t]}.\nDone when its synthetic check passes.",
             "html_url": f"https://github.com/example-owner/example-repo/milestone/{n}"}
            for t, n in milestones]
        self.world["repos/{owner}/{repo}/git/matching-refs/heads/release-"] = [
            {"ref": f"refs/heads/release-{t}"} for t, n in milestones]
        for t, n in milestones:
            self.world[f"repos/{{owner}}/{{repo}}/issues?milestone={n}&state=all&per_page=100"] = []
        self.save_world()
        self.git(self.repo, "checkout", "-qb", f"release-{version}")
        self.commit(self.repo)
        (self.public/"CHANGELOG.md").write_text(published)
        self.commit(self.public)
        self.data["public_base"] = self.git(self.public, "rev-parse", "HEAD").stdout.strip()

    def approve_prepared(self, version, changelog, roadmap, entry):
        self.approve(changelog=changelog, roadmap=roadmap)
        self.data["version"] = version
        self.data["entry"] = entry
        review = next(r for r in self.data["claim_reviews"] if r["path"] == "CHANGELOG.md")
        for section in changelog.split("\n## ")[1:]:
            if "[Full release on GitHub]" in section:
                review["claims"].append({"text": section[section.index("Fixture-tested:"):
                                                         section.index("\n\n[Full release")],
                                         "status": "fixture-tested", "evidence": "docs/evidence/check.md#fixture"})
        self.save_plan()

    def test_p7_combined_0_0_6_to_0_0_12_keeps_every_section_in_version_order(self):
        milestones = [("0.0.6", 2), ("0.0.7", 4), ("0.0.8", 6), ("0.0.9", 12),
                      ("0.0.10", 11), ("0.0.11", 14), ("0.0.12", 16), ("0.0.13", 17)]
        self.prepare("0.0.12", specs=[
            (4706, 2, "Fixture-tested: Version six adds synthetic sets."),
            (4707, 4, "Fixture-tested: Version seven adds synthetic helpers."),
            (4708, 6, "Fixture-tested: Version eight adds a synthetic service."),
            (4709, 12, "Fixture-tested: Version nine adds synthetic loops."),
            (4710, 11, "Fixture-tested: Version ten adds a synthetic cockpit."),
            (4711, 14, "Fixture-tested: Version eleven adds synthetic decisions."),
            (4712, 16, "Fixture-tested: Version twelve adds a synthetic terminal.")],
            lines=[(4601, "added", 16), (4602, "added", 17), (4604, "added", 11), (4606, "added", 14),
                   (4607, "added", 6), (4609, "added", 2), (4613, "fixed", 11), (4618, "added", 4),
                   (4620, "added", 12), (4625, "changed", 6), (4631, "fixed", 2), (4637, "fixed", 16),
                   (4642, "fixed", 2), (4653, "changed", 2), (4664, "security", 2)],
            milestones=milestones, published=COMBINED_BASE)
        entry = [{"version": v, "spec": 4700+int(v.split(".")[2]), "date": f"2026-02-{int(v.split('.')[2]):02d}",
                  "tested": f"Fixture-tested: Synthetic set {w} passes; live use remains unverified."}
                 for v, w in (("0.0.12", "twelve"), ("0.0.11", "eleven"), ("0.0.10", "ten"), ("0.0.9", "nine"),
                              ("0.0.8", "eight"), ("0.0.7", "seven"), ("0.0.6", "six"))]
        self.approve_prepared("0.0.12", COMBINED_CHANGELOG, COMBINED_ROADMAP, entry)
        result = self.check(version="0.0.12")
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        actual = (self.stage/"export/CHANGELOG.md").read_text()
        self.assertEqual(actual, COMBINED_CHANGELOG)
        self.assertEqual([line for line in actual.splitlines() if line.startswith("## ")],
                         ["## 0.0.12 · 2026-02-12", "## 0.0.11 · 2026-02-11", "## 0.0.10 · 2026-02-10",
                          "## 0.0.9 · 2026-02-09", "## 0.0.8 · 2026-02-08", "## 0.0.7 · 2026-02-07",
                          "## 0.0.6 · 2026-02-06", "## 0.0.5 · 2026-01-05"])
        self.assertNotIn("4602", actual)
        self.assertTrue(actual.endswith(COMBINED_BASE.removeprefix("# Changelog\n\n")))

    def test_p7_one_version_after_the_combined_release_adds_one_section(self):
        self.prepare("0.0.13", specs=[(4713, 17, "Fixture-tested: Version thirteen adds synthetic patches.")],
                     lines=[(4601, "added", 16), (4602, "fixed", 17), (4615, "added", 17)],
                     milestones=[("0.0.12", 16), ("0.0.13", 17)], published=COMBINED_CHANGELOG)
        self.world["repos/{owner}/{repo}/milestones?state=all&per_page=100"].pop(0)
        self.world["repos/{owner}/{repo}/git/matching-refs/heads/release-"].pop(0)
        self.save_world()
        self.approve_prepared("0.0.13", ONE_VERSION_CHANGELOG, ONE_VERSION_ROADMAP, {
            "spec": 4713, "date": "2026-02-13",
            "tested": "Fixture-tested: Synthetic set thirteen passes; live use remains unverified."})
        result = self.check(version="0.0.13")
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        actual = (self.stage/"export/CHANGELOG.md").read_bytes()
        self.assertEqual(actual, ONE_VERSION_CHANGELOG.encode())
        self.assertTrue(actual.endswith(COMBINED_CHANGELOG.removeprefix("# Changelog\n\n").encode()))

    def test_entry_worker_fallback_and_template_isolation(self):
        self.assertIsNotNone(globals().get("_run_entry_check"), "_run_entry_check helper missing")
        self.assertIsNotNone(globals().get("_ENTRY_TEMPLATE"), "_ENTRY_TEMPLATE missing")
        plan_before = self.plan.read_bytes()
        world_before = self.world_path.read_bytes()
        ok = self.check()
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        worker = getattr(base._WORKERS, "proc", None)
        if sys.platform.startswith("linux"):
            self.assertIsNotNone(worker)
        roadmap = self.cli.parent.parent / "roadmap/roadmap.py"
        for path, replacement, marker in (
            (self.bin / "gh", b"#!/bin/sh\necho custom-gh-fallback >&2\nexit 42\n", None),
            (self.bin / "git", b"#!/bin/sh\nexit 42\n", None),
            (roadmap, b"import sys\nprint('custom-roadmap-fallback', file=sys.stderr)\nsys.exit(42)\n", "custom-roadmap-fallback"),
        ):
            with self.subTest(tool=path.name):
                self.outputs_clear()
                original = path.read_bytes()
                try:
                    path.write_bytes(replacement)
                    res = self.check()
                    self.assertEqual((res.returncode, res.stdout), (1, ""))
                    self.assertEqual(self.plan.read_bytes(), plan_before)
                    self.assertEqual(self.world_path.read_bytes(), world_before)
                    if marker:
                        self.assertIn(marker, (self.evidence / "roadmap.log").read_text())
                finally:
                    path.write_bytes(original)
        self.outputs_clear()
        retry = self.check()
        self.assertEqual(retry.returncode, 0, retry.stdout + retry.stderr)
        self.assertEqual(self.plan.read_bytes(), plan_before)
        if worker:
            self.assertIs(base._WORKERS.proc, worker)
            self.assertIsNone(worker.poll())
        tpl_root = _ENTRY_TEMPLATE["root"]
        tpl_before = (tpl_root / "plan.json").read_bytes()

        def mutate_or_check(mutate):
            case = EntryCheck("test_exact_entry_and_public_roadmap")
            case.setUp()
            try:
                if mutate:
                    (case.repo / "changes/4101.md").write_text("kind: fixed\n\nMutated.\n")
                    case.plan.write_text("{}")
                    case.world_path.write_text("{}")
                    return 0
                return case.check().returncode
            finally:
                case.doCleanups()

        with ThreadPoolExecutor(2) as pool:
            f1, f2 = pool.submit(mutate_or_check, True), pool.submit(mutate_or_check, False)
            self.assertEqual((f1.result(), f2.result()), (0, 0))
        self.assertEqual((tpl_root / "plan.json").read_bytes(), tpl_before)
        src = SourceCheck("test_versioned_line_passes")
        src.setUp()
        try:
            src.issue(4101, {"number": 23, "title": "0.1.1"}); src.plant(4101); src.commit("v")
            (src.bin / "gh").write_bytes(b"#!/bin/sh\necho custom-source-gh >&2\nexit 42\n")
            self.assertEqual(src.run_check("changes/").returncode, 1)
        finally:
            src.doCleanups()


COMBINED_BASE = "# Changelog\n\n## 0.0.5 · 2026-01-05\n\nContext: Earlier public entry.  \n"
COMBINED_CHANGELOG = """# Changelog

## 0.0.12 · 2026-02-12

Fixture-tested: Version twelve adds a synthetic terminal.

- Fixture-tested: Synthetic case 4601 passes.
- Fixture-tested: Synthetic case 4637 passes.

Fixture-tested: Synthetic set twelve passes; live use remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.12)

## 0.0.11 · 2026-02-11

Fixture-tested: Version eleven adds synthetic decisions.

- Fixture-tested: Synthetic case 4606 passes.

Fixture-tested: Synthetic set eleven passes; live use remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.12)

## 0.0.10 · 2026-02-10

Fixture-tested: Version ten adds a synthetic cockpit.

- Fixture-tested: Synthetic case 4604 passes.
- Fixture-tested: Synthetic case 4613 passes.

Fixture-tested: Synthetic set ten passes; live use remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.12)

## 0.0.9 · 2026-02-09

Fixture-tested: Version nine adds synthetic loops.

- Fixture-tested: Synthetic case 4620 passes.

Fixture-tested: Synthetic set nine passes; live use remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.12)

## 0.0.8 · 2026-02-08

Fixture-tested: Version eight adds a synthetic service.

- Fixture-tested: Synthetic case 4607 passes.
- Fixture-tested: Synthetic case 4625 passes.

Fixture-tested: Synthetic set eight passes; live use remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.12)

## 0.0.7 · 2026-02-07

Fixture-tested: Version seven adds synthetic helpers.

- Fixture-tested: Synthetic case 4618 passes.

Fixture-tested: Synthetic set seven passes; live use remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.12)

## 0.0.6 · 2026-02-06

Fixture-tested: Version six adds synthetic sets.

- Fixture-tested: Synthetic case 4609 passes.
- Fixture-tested: Synthetic case 4631 passes.
- Fixture-tested: Synthetic case 4642 passes.
- Fixture-tested: Synthetic case 4653 passes.
- Fixture-tested: Synthetic case 4664 passes.

Fixture-tested: Synthetic set six passes; live use remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.12)

## 0.0.5 · 2026-01-05

Context: Earlier public entry.  
"""
COMBINED_ROADMAP = """# OpenWiz roadmap

What is being built now, and what comes next.

## Now

- **0.0.6**, built: You can view synthetic set six.
- **0.0.7**, built: You can view synthetic set seven.
- **0.0.8**, built: You can view synthetic set eight.
- **0.0.9**, built: You can view synthetic set nine.
- **0.0.10**, built: You can view synthetic set ten.
- **0.0.11**, built: You can view synthetic set eleven.
- **0.0.12**, built: You can view synthetic set twelve.
- **0.0.13**, built: You can view synthetic set thirteen.

## Next

- None right now.
"""
ONE_VERSION_CHANGELOG = "# Changelog\n\n" + """## 0.0.13 · 2026-02-13

Fixture-tested: Version thirteen adds synthetic patches.

- Fixture-tested: Synthetic case 4602 passes.
- Fixture-tested: Synthetic case 4615 passes.

Fixture-tested: Synthetic set thirteen passes; live use remains unverified.

[Full release on GitHub](https://github.com/example-owner/example-release/releases/tag/v0.0.13)

""" + COMBINED_CHANGELOG.removeprefix("# Changelog\n\n")
ONE_VERSION_ROADMAP = """# OpenWiz roadmap

What is being built now, and what comes next.

## Now

- **0.0.13**, built: You can view synthetic set thirteen.

## Next

- None right now.
"""

class SourceCheck(unittest.TestCase):
    def _seed_source(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="entry-source-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo, self.bin, self.world_path = self.root / "source", self.root / "bin", self.root / "world.json"
        self.repo.mkdir(); self.bin.mkdir()
        self.world = {}
        self.env = dict(os.environ, **_GIT_ENV, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                        ENTRY_WORLD=str(self.world_path))
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "https://github.com/example-owner/example-repo.git")
        (self.repo / "changes").mkdir()
        (self.repo / "changes/README.md").write_text("Synthetic contract.\n")
        self.commit("base")
        self.base = self.git("rev-parse", "HEAD").stdout.strip()
        fake = self.bin / "gh"; fake.write_text(_ENTRY_GH_SCRIPT); fake.chmod(0o755)
        self.save()

    def setUp(self):
        tpl = _source_template()
        self.tmp = tempfile.TemporaryDirectory(prefix="entry-source-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copytree(tpl["root"], self.root, symlinks=True, dirs_exist_ok=True)
        self.repo, self.bin, self.world_path = self.root / "source", self.root / "bin", self.root / "world.json"
        self.world, self.base = {}, tpl["base"]
        self.env = dict(os.environ, **_GIT_ENV, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                        ENTRY_WORLD=str(self.world_path))

    def git(self, *args):
        result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", self.repo, *args],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def save(self):
        self.world_path.write_text(json.dumps(self.world))

    def issue(self, number, milestone):
        self.world[f"repos/{{owner}}/{{repo}}/issues/{number}"] = {
            "number": number, "body": "", "milestone": milestone, "pull_request": None,
            "sub_issues_summary": {"total": 0}}
        self.save()

    def plant(self, number, sentence="Synthetic entry."):
        path = self.repo / f"changes/{number}.md"
        path.write_text(f"kind: added\n\n{sentence}\n")
        return path

    def run_entry(self, *args):
        return _run_entry_cli(["--repo", str(self.repo), *args], self.env, self.bin)

    def run_check(self, *extra):
        return self.run_entry("--base", self.base, *extra)

    def test_changed_line_without_a_version_milestone_fails(self):
        self.issue(7001, None)
        self.plant(7001)
        self.commit("unversioned")
        result = self.run_check("changes/")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("entry: ticket 7001 has no version milestone", result.stderr)
        self.assertNotIn("entry: pass", result.stdout)

    def test_versioned_line_passes(self):
        self.issue(4101, {"number": 23, "title": "0.1.1"})
        self.plant(4101, "You can check a changelog line before it merges.")
        self.commit("versioned")
        result = self.run_check("changes/")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "entry: pass (1 changelog line)")

    def test_infra_milestone_is_not_a_version(self):
        self.issue(7001, {"number": 8, "title": "Infra"})
        self.plant(7001)
        self.commit("infra")
        result = self.run_check("changes/")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("entry: ticket 7001 has no version milestone", result.stderr)

    def test_named_path_ignores_another_unversioned_line(self):
        self.issue(7001, None)
        self.plant(7001)
        self.issue(4101, {"number": 23, "title": "0.1.1"})
        self.plant(4101, "You can check a changelog line before it merges.")
        self.commit("both")
        result = self.run_entry("changes/4101.md")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "entry: pass (1 changelog line)")
        self.assertNotIn("7001", result.stdout + result.stderr)

    def test_versioned_change_ignores_an_older_unversioned_line(self):
        self.issue(7001, None)
        self.plant(7001)
        self.commit("already merged")
        self.base = self.git("rev-parse", "HEAD").stdout.strip()
        self.issue(4101, {"number": 23, "title": "0.1.1"})
        self.plant(4101, "You can check a changelog line before it merges.")
        self.commit("versioned")
        result = self.run_check("changes/")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "entry: pass (1 changelog line)")

    def test_readme_only_diff_passes(self):
        (self.repo / "changes/README.md").write_text("Synthetic contract, revised.\n")
        self.commit("readme")
        result = self.run_check("changes/")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("entry: pass (no changed changelog line)", result.stdout)

    def test_directory_check_needs_a_base(self):
        result = self.run_entry("changes/")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("entry: checking a changes directory needs --base", result.stderr)

    def test_moved_line_needs_an_exclusion_rather_than_a_milestone(self):
        import entry as entry_mod
        number = 121
        raw = (Path(__file__).resolve().parents[2] / f"changes/{number}.md").read_bytes()
        self.assertEqual(entry_mod.sha(raw), entry_mod.MOVED[number][1])
        self.assertIsNone(entry_mod.MOVED[number][0])
        (self.repo / f"changes/{number}.md").write_bytes(raw)
        self.commit("moved")
        result = self.run_check("changes/")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"entry: changes/{number}.md: ClosedWiz #{number} has no OpenWiz ticket", result.stderr)
        self.assertNotIn("no version milestone", result.stderr)
        check = SimpleNamespace(args=SimpleNamespace(repo=str(self.repo)))
        head = self.git("rev-parse", "HEAD").stdout.strip()
        _paths, tickets = entry_mod.source_lines(
            check, head, {f"changes/{number}.md": entry_mod.sha(raw)}, only=[f"changes/{number}.md"])
        self.assertEqual(tickets, [])

    def test_invalid_filename_fails(self):
        (self.repo / "changes/not-a-ticket.md").write_text("kind: added\n\nNo ticket.\n")
        self.commit("bad name")
        result = self.run_check("changes/")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("entry: invalid changelog filename changes/not-a-ticket.md", result.stderr)

    def test_moved_collision_rename_passes_and_tampered_or_unmapped_fails(self):
        import entry as entry_mod
        repo_root = Path(__file__).resolve().parents[2]
        raw_121 = (repo_root / "changes/121.md").read_bytes()
        self.assertEqual(entry_mod.sha(raw_121), entry_mod.MOVED[121][1])
        self.assertIsNone(entry_mod.MOVED[121][0])
        (self.repo / "changes/closedwiz-121.md").write_bytes(raw_121)
        self.issue(121, {"number": 23, "title": "0.1.1"})
        self.plant(121, "You can rename a colliding moved line.")
        raw_2986 = (repo_root / "changes/2986.md").read_bytes()
        self.assertEqual(entry_mod.sha(raw_2986), entry_mod.MOVED[2986][1])
        self.assertIsNotNone(entry_mod.MOVED[2986][0])
        (self.repo / "changes/closedwiz-2986.md").write_bytes(raw_2986)
        self.commit("collision renames")
        result = self.run_check("changes/")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "entry: pass (3 changelog lines)")
        named = self.run_entry("--", "changes/121.md", "changes/closedwiz-121.md")
        self.assertEqual(named.returncode, 0, named.stdout + named.stderr)
        (self.repo / "changes/closedwiz-121.md").write_text("kind: added\n\nTampered moved line.\n")
        self.commit("tampered")
        tampered = self.run_check("changes/")
        self.assertEqual(tampered.returncode, 1, tampered.stdout + tampered.stderr)
        self.assertIn("changes/closedwiz-121.md", tampered.stderr)
        (self.repo / "changes/closedwiz-121.md").write_bytes(raw_121)
        (self.repo / "changes/closedwiz-999999.md").write_text("kind: added\n\nUnmapped moved line.\n")
        self.commit("unmapped")
        unmapped = self.run_check("changes/")
        self.assertEqual(unmapped.returncode, 1, unmapped.stdout + unmapped.stderr)
        self.assertIn("ClosedWiz #999999 is not in the moved-number map", unmapped.stderr)


def load_tests(loader, tests, pattern):
    names = lambda case: (case(name) for name in case.__dict__ if name.startswith("test_"))
    return unittest.TestSuite([*names(EntryCheck), *names(SourceCheck)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
