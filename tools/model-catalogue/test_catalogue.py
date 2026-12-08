#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "tools/model-catalogue/check.py"
WORKFLOW = ROOT / ".github/workflows/model-catalogue.yml"
MODELS_RS = ROOT / "crates/core/src/models/mod.rs"


def make_executable(path, body):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(body, encoding="utf-8")
    os.chmod(tmp, 0o755)
    os.replace(tmp, path)


class ModelCatalogueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="openwiz-model-cat-"))
        self.repo = self.tmp / "repo"
        self.remote = self.tmp / "remote.git"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.gh_log = self.tmp / "gh.log"
        make_executable(
            self.bin / "gh",
            "#!/bin/sh\n"
            "printf '%s\\n' \"$*\" >> \"$FAKE_GH_LOG\"\n"
            "if [ \"$1\" = \"pr\" ] && [ \"$2\" = \"list\" ]; then printf '[]\\n'; exit 0; fi\n"
            "if [ \"$1\" = \"pr\" ] && [ \"$2\" = \"create\" ]; then printf 'https://example.invalid/pr/1\\n'; exit 0; fi\n"
            "exit 1\n",
        )
        self.git_env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        subprocess.run(["git", "init", "--bare", "-q", str(self.remote)], env=self.git_env, check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], env=self.git_env, check=True)
        for key, val in [("user.name", "Synthetic"), ("user.email", "syn@example.invalid")]:
            subprocess.run(["git", "-C", str(self.repo), "config", key, val], env=self.git_env, check=True)
        target = self.repo / "crates/core/src/models/mod.rs"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(MODELS_RS, target)
        subprocess.run(["git", "-C", str(self.repo), "add", "."], env=self.git_env, check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "seed"], env=self.git_env, check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", str(self.remote)], env=self.git_env, check=True)
        subprocess.run(["git", "-C", str(self.repo), "push", "-q", "-u", "origin", "main"], env=self.git_env, check=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_check(self, fixture, open_pr=False):
        env = dict(self.git_env)
        env["PATH"] = f"{self.bin}:{env.get('PATH', '')}"
        env["FAKE_GH_LOG"] = str(self.gh_log)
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
        report = json.loads(res.stdout)
        self.assertTrue(report["changed"])
        self.assertEqual(report["added"], ["claude-fable-2", "gpt-7.1-spark"])
        text = (self.repo / "crates/core/src/models/mod.rs").read_text(encoding="utf-8")
        self.assertIn('"claude-fable-2"', text)
        self.assertIn('"Fable 2"', text)
        self.assertIn('"gpt-7.1-spark"', text)
        calls = self.gh_log.read_text(encoding="utf-8")
        self.assertIn("pr create", calls)

        self.gh_log.unlink()
        again = self.run_check(fixture, open_pr=True)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertFalse(json.loads(again.stdout)["changed"])
        self.assertFalse(self.gh_log.exists())

    def test_unchanged_fixture_does_nothing(self):
        fixture = self.tmp / "same.json"
        fixture.write_text(json.dumps({
            "claude-code": [{"model": "claude-opus-5-5", "display_name": "Opus 5.5", "efforts": ["low", "medium", "high", "max"]}],
            "codex": [{"model": "gpt-6.2-sol", "display_name": "Sol 6.2", "efforts": ["low", "medium", "high", "xhigh"]}],
        }), encoding="utf-8")
        before = (self.repo / "crates/core/src/models/mod.rs").read_bytes()
        res = self.run_check(fixture, open_pr=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(json.loads(res.stdout)["changed"])
        self.assertEqual((self.repo / "crates/core/src/models/mod.rs").read_bytes(), before)
        self.assertFalse(self.gh_log.exists())

    def test_malformed_or_invalid_fixture_fails_closed_without_writing(self):
        before = (self.repo / "crates/core/src/models/mod.rs").read_bytes()
        for name, body in [
            ("broken.json", "{not json"),
            ("empty.json", "{}"),
            ("bad-id.json", json.dumps({"codex": [{"model": "bad id!"}]})),
        ]:
            fixture = self.tmp / name
            fixture.write_text(body, encoding="utf-8")
            res = self.run_check(fixture, open_pr=True)
            self.assertNotEqual(res.returncode, 0, name)
            self.assertEqual((self.repo / "crates/core/src/models/mod.rs").read_bytes(), before, name)
            self.assertFalse(self.gh_log.exists(), name)

    def test_workflow_schedule_and_pinning(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("schedule:", text)
        self.assertIn("cron:", text)
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", text)
        self.assertIn("tools/model-catalogue/check.py", text)
        for line in text.splitlines():
            if "run:" in line:
                self.assertNotIn("${{", line)


if __name__ == "__main__":
    unittest.main()
