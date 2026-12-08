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
        self.repo = self.tmp / "repo"
        self.git_env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        git = lambda *a: subprocess.run(["git", *a], env=self.git_env, check=True)
        git("init", "-q", "-b", "main", str(self.repo))
        git("-C", str(self.repo), "config", "user.name", "Synthetic")
        git("-C", str(self.repo), "config", "user.email", "syn@example.invalid")
        target = self.repo / "crates/core/src/models/mod.rs"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(MODELS_RS, target)
        git("-C", str(self.repo), "add", ".")
        git("-C", str(self.repo), "commit", "-q", "-m", "seed")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_check(self, fixture, commit=False):
        cmd = [sys.executable, "-I", str(CHECK), "--repo", str(self.repo), "--input", str(fixture)]
        if commit:
            cmd.append("--commit")
        return subprocess.run(cmd, env=self.git_env, capture_output=True, text=True, check=False)

    def test_added_model_updates_catalogue_commits_and_is_idempotent(self):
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
        res = self.run_check(fixture, commit=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        report = json.loads(res.stdout)
        self.assertTrue(report["changed"])
        self.assertEqual(report["added"], ["claude-fable-2", "gpt-7.1-spark"])
        self.assertIn("2 added", report["title"])
        text = (self.repo / "crates/core/src/models/mod.rs").read_text(encoding="utf-8")
        for token in ('"claude-fable-2"', '"Fable 2"', '"gpt-7.1-spark"'):
            self.assertIn(token, text)
        branch = subprocess.run(
            ["git", "-C", str(self.repo), "branch", "--show-current"],
            env=self.git_env, capture_output=True, text=True, check=True,
        ).stdout.strip()
        self.assertEqual(branch, report["branch"])
        again = self.run_check(fixture, commit=True)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertFalse(json.loads(again.stdout)["changed"])

    def test_unchanged_and_invalid_fixtures_make_no_changes(self):
        target = self.repo / "crates/core/src/models/mod.rs"
        before = target.read_bytes()
        head_before = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"],
            env=self.git_env, capture_output=True, text=True, check=True,
        ).stdout.strip()
        same = self.tmp / "same.json"
        same.write_text(json.dumps({
            "claude-code": [{"model": "claude-opus-5-5", "display_name": "Opus 5.5", "efforts": ["low", "medium", "high", "max"]}],
            "codex": [{"model": "gpt-6.2-sol", "display_name": "Sol 6.2", "efforts": ["low", "medium", "high", "xhigh"]}],
        }), encoding="utf-8")
        ok = self.run_check(same, commit=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertFalse(json.loads(ok.stdout)["changed"])
        self.assertEqual(target.read_bytes(), before)
        for name, body in [("broken", "{bad"), ("empty", "{}"), ("bad-id", json.dumps({"codex": [{"model": "bad id!"}]}))]:
            bad = self.tmp / f"{name}.json"
            bad.write_text(body, encoding="utf-8")
            res = self.run_check(bad, commit=True)
            self.assertNotEqual(res.returncode, 0, name)
            self.assertEqual(target.read_bytes(), before, name)
        head_after = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"],
            env=self.git_env, capture_output=True, text=True, check=True,
        ).stdout.strip()
        self.assertEqual(head_after, head_before)

    def test_workflow_schedule_pinning_and_pr_opening(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        for needle in (
            "schedule:", "cron:", "workflow_dispatch:",
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
            "tools/model-catalogue/check.py", "gh pr create",
        ):
            self.assertIn(needle, text)
        for line in text.splitlines():
            if "run:" in line:
                self.assertNotIn("${{", line)


if __name__ == "__main__":
    unittest.main()
