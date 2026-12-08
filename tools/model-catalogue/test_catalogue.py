#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "tools/model-catalogue/check.py"
WORKFLOW = ROOT / ".github/workflows/model-catalogue.yml"
MODELS_RS = ROOT / "crates/core/src/models/mod.rs"


class ModelCatalogueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="openwiz-model-cat-"))
        self.repo, self.remote, self.bin = self.tmp / "repo", self.tmp / "remote.git", self.tmp / "bin"
        self.bin.mkdir()
        self.gh_log = self.tmp / "gh.log"
        gh = self.bin / "gh"
        tmp = gh.with_suffix(".tmp")
        tmp.write_text(
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$FAKE_GH_LOG\"\n"
            "[ \"$1 $2\" = \"pr list\" ] && printf '[]\\n' && exit 0\n"
            "[ \"$1 $2\" = \"pr create\" ] && printf 'https://example.invalid/pr/1\\n' && exit 0\nexit 1\n",
            encoding="utf-8",
        )
        os.chmod(tmp, 0o755)
        os.replace(tmp, gh)
        self.git_env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        git = lambda *a: subprocess.run(["git", *a], env=self.git_env, check=True)
        git("init", "--bare", "-q", str(self.remote))
        git("init", "-q", "-b", "main", str(self.repo))
        git("-C", str(self.repo), "config", "user.name", "Synthetic")
        git("-C", str(self.repo), "config", "user.email", "syn@example.invalid")
        target = self.repo / "crates/core/src/models/mod.rs"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(MODELS_RS, target)
        git("-C", str(self.repo), "add", ".")
        git("-C", str(self.repo), "commit", "-q", "-m", "seed")
        git("-C", str(self.repo), "remote", "add", "origin", str(self.remote))
        git("-C", str(self.repo), "push", "-q", "-u", "origin", "main")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_check(self, fixture, open_pr=False):
        env = dict(self.git_env, PATH=f"{self.bin}:{os.environ.get('PATH', '')}", FAKE_GH_LOG=str(self.gh_log))
        cmd = [sys.executable, "-I", str(CHECK), "--repo", str(self.repo), "--fixture", str(fixture)]
        if open_pr:
            cmd.append("--open-pr")
        return subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)

    def test_added_model_updates_catalogue_and_opens_pr_then_is_idempotent(self):
        fixture = self.tmp / "added.json"
        fixture.write_text(json.dumps({
            "claude-code": [
                {"model": "claude-opus-5-5", "display_name": "Opus 5.5", "efforts": ["low", "medium", "high", "max"]},
                {"model": "claude-fable-2", "display_name": "Fable 2", "efforts": ["low", "medium", "high", "max"]},
            ],
            "codex": [
                {"model": "gpt-6.2-sol", "display_name": "Sol 6.2", "efforts": ["low", "medium", "high", "xhigh"]},
                {"model": "gpt-7.1-spark", "efforts": ["medium", "high"]},
            ],
        }), encoding="utf-8")
        res = self.run_check(fixture, open_pr=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["added"], ["claude-fable-2", "gpt-7.1-spark"])
        text = (self.repo / "crates/core/src/models/mod.rs").read_text(encoding="utf-8")
        for token in ('"claude-fable-2"', '"Fable 2"', '"gpt-7.1-spark"'):
            self.assertIn(token, text)
        self.assertIn("pr create", self.gh_log.read_text(encoding="utf-8"))
        self.gh_log.unlink()
        again = self.run_check(fixture, open_pr=True)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertFalse(json.loads(again.stdout)["changed"])
        self.assertFalse(self.gh_log.exists())

    def test_unchanged_and_invalid_fixtures_make_no_changes(self):
        target = self.repo / "crates/core/src/models/mod.rs"
        before = target.read_bytes()
        same = self.tmp / "same.json"
        same.write_text(json.dumps({
            "claude-code": [{"model": "claude-opus-5-5", "display_name": "Opus 5.5", "efforts": ["low", "medium", "high", "max"]}],
            "codex": [{"model": "gpt-6.2-sol", "display_name": "Sol 6.2", "efforts": ["low", "medium", "high", "xhigh"]}],
        }), encoding="utf-8")
        ok = self.run_check(same, open_pr=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertFalse(json.loads(ok.stdout)["changed"])
        self.assertEqual(target.read_bytes(), before)
        self.assertFalse(self.gh_log.exists())
        for name, body in [("broken", "{bad"), ("empty", "{}"), ("bad-id", json.dumps({"codex": [{"model": "bad id!"}]}))]:
            bad = self.tmp / f"{name}.json"
            bad.write_text(body, encoding="utf-8")
            res = self.run_check(bad, open_pr=True)
            self.assertNotEqual(res.returncode, 0, name)
            self.assertEqual(target.read_bytes(), before, name)
            self.assertFalse(self.gh_log.exists(), name)

    def test_workflow_schedule_and_pinning(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        for needle in ("schedule:", "cron:", "workflow_dispatch:", "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", "tools/model-catalogue/check.py"):
            self.assertIn(needle, text)
        for line in text.splitlines():
            if "run:" in line:
                self.assertNotIn("${{", line)


if __name__ == "__main__":
    unittest.main()
