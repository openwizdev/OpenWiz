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

    def run_check(self, fixture, commit=False, repo=None):
        cmd = [sys.executable, "-I", str(CHECK), "--repo", str(repo or self.repo), "--input", str(fixture)]
        if commit:
            cmd.append("--commit")
        return subprocess.run(cmd, env=self.git_env, capture_output=True, text=True, check=False)

    def git_out(self, repo, *args, check=True):
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            env=self.git_env,
            capture_output=True,
            text=True,
            check=check,
        )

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

    def test_second_update_on_fresh_clone_fast_forwards_and_preserves_on_failed_retry(self):
        remote = self.tmp / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], env=self.git_env, check=True)
        self.git_out(self.repo, "remote", "add", "origin", str(remote))
        self.git_out(self.repo, "push", "-q", "-u", "origin", "main")

        day1 = self.tmp / "day1.json"
        day1.write_text(json.dumps({
            "claude-code": [{"model": "claude-fable-2", "display_name": "Fable 2", "efforts": ["medium", "high"]}],
        }), encoding="utf-8")
        r1 = self.run_check(day1, commit=True)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        branch = json.loads(r1.stdout)["branch"]
        self.git_out(self.repo, "push", "-q", "-u", "origin", branch)
        day1_oid = self.git_out(remote, "rev-parse", f"refs/heads/{branch}").stdout.strip()

        clone2 = self.tmp / "clone2"
        subprocess.run(["git", "clone", "-q", str(remote), str(clone2)], env=self.git_env, check=True)
        self.git_out(clone2, "config", "user.name", "Synthetic")
        self.git_out(clone2, "config", "user.email", "syn@example.invalid")
        day2 = self.tmp / "day2.json"
        day2.write_text(json.dumps({
            "codex": [{"model": "gpt-7.1-spark", "efforts": ["medium", "high"]}],
        }), encoding="utf-8")
        r2 = self.run_check(day2, commit=True, repo=clone2)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(json.loads(r2.stdout)["added"], ["gpt-7.1-spark"])
        push2 = self.git_out(clone2, "push", "-u", "origin", branch, check=False)
        self.assertEqual(push2.returncode, 0, push2.stderr)
        day2_oid = self.git_out(remote, "rev-parse", f"refs/heads/{branch}").stdout.strip()
        self.assertEqual(
            self.git_out(remote, "merge-base", "--is-ancestor", day1_oid, day2_oid, check=False).returncode,
            0,
        )
        remote_mod = self.git_out(remote, "show", f"refs/heads/{branch}:crates/core/src/models/mod.rs").stdout
        self.assertIn('"claude-fable-2"', remote_mod)
        self.assertIn('"gpt-7.1-spark"', remote_mod)

        clone3 = self.tmp / "clone3"
        subprocess.run(["git", "clone", "-q", str(remote), str(clone3)], env=self.git_env, check=True)
        self.git_out(clone3, "config", "user.name", "Synthetic")
        self.git_out(clone3, "config", "user.email", "syn@example.invalid")
        same_as_open = self.tmp / "same_open.json"
        same_as_open.write_text(json.dumps({
            "claude-code": [{"model": "claude-fable-2", "display_name": "Fable 2", "efforts": ["medium", "high"]}],
            "codex": [{"model": "gpt-7.1-spark", "efforts": ["medium", "high"]}],
        }), encoding="utf-8")
        before_bytes = (clone3 / "crates/core/src/models/mod.rs").read_bytes()
        r_same = self.run_check(same_as_open, commit=True, repo=clone3)
        self.assertEqual(r_same.returncode, 0, r_same.stderr)
        self.assertFalse(json.loads(r_same.stdout)["changed"])
        self.assertEqual(self.git_out(clone3, "branch", "--show-current").stdout.strip(), "main")
        self.assertEqual((clone3 / "crates/core/src/models/mod.rs").read_bytes(), before_bytes)

        partial = self.tmp / "partial.json"
        partial.write_text('{"codex": [', encoding="utf-8")
        r_bad = self.run_check(partial, commit=True, repo=clone3)
        self.assertNotEqual(r_bad.returncode, 0)
        self.assertEqual(self.git_out(clone3, "branch", "--show-current").stdout.strip(), "main")
        self.assertEqual((clone3 / "crates/core/src/models/mod.rs").read_bytes(), before_bytes)
        self.assertEqual(self.git_out(remote, "rev-parse", f"refs/heads/{branch}").stdout.strip(), day2_oid)

        day3 = self.tmp / "day3.json"
        day3.write_text(json.dumps({
            "claude-code": [{"model": "claude-fable-3", "display_name": "Fable 3", "efforts": ["high"]}],
        }), encoding="utf-8")
        r3 = self.run_check(day3, commit=True, repo=clone3)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        push3 = self.git_out(clone3, "push", "-u", "origin", branch, check=False)
        self.assertEqual(push3.returncode, 0, push3.stderr)
        remote_mod3 = self.git_out(remote, "show", f"refs/heads/{branch}:crates/core/src/models/mod.rs").stdout
        for token in ('"claude-fable-2"', '"gpt-7.1-spark"', '"claude-fable-3"'):
            self.assertIn(token, remote_mod3)

    def test_existing_local_and_merged_remote_branches_continue_without_diverging(self):
        day1 = self.tmp / "local1.json"
        day1.write_text(json.dumps({
            "claude-code": [{"model": "claude-fable-2", "display_name": "Fable 2", "efforts": ["high"]}],
        }), encoding="utf-8")
        r1 = self.run_check(day1, commit=True)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        branch = json.loads(r1.stdout)["branch"]
        day1_oid = self.git_out(self.repo, "rev-parse", f"refs/heads/{branch}").stdout.strip()

        self.git_out(self.repo, "checkout", "-q", "main")
        day2 = self.tmp / "local2.json"
        day2.write_text(json.dumps({
            "codex": [{"model": "gpt-7.1-spark", "efforts": ["high"]}],
        }), encoding="utf-8")
        r2 = self.run_check(day2, commit=True)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        day2_oid = self.git_out(self.repo, "rev-parse", f"refs/heads/{branch}").stdout.strip()
        self.assertEqual(
            self.git_out(self.repo, "merge-base", "--is-ancestor", day1_oid, day2_oid, check=False).returncode,
            0,
        )
        local_mod = (self.repo / "crates/core/src/models/mod.rs").read_text(encoding="utf-8")
        self.assertIn('"claude-fable-2"', local_mod)
        self.assertIn('"gpt-7.1-spark"', local_mod)

        remote = self.tmp / "merged-remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], env=self.git_env, check=True)
        self.git_out(self.repo, "remote", "add", "origin", str(remote))
        self.git_out(self.repo, "push", "-q", "-u", "origin", branch)
        self.git_out(self.repo, "checkout", "-q", "main")
        self.git_out(self.repo, "merge", "-q", "--ff-only", branch)
        (self.repo / "post-merge.txt").write_text("after merge\n", encoding="utf-8")
        self.git_out(self.repo, "add", "post-merge.txt")
        self.git_out(self.repo, "commit", "-q", "-m", "post-merge main commit")
        main_after_merge = self.git_out(self.repo, "rev-parse", "HEAD").stdout.strip()
        self.git_out(self.repo, "push", "-q", "-u", "origin", "main")

        fresh = self.tmp / "fresh-after-merge"
        subprocess.run(["git", "clone", "-q", str(remote), str(fresh)], env=self.git_env, check=True)
        self.git_out(fresh, "config", "user.name", "Synthetic")
        self.git_out(fresh, "config", "user.email", "syn@example.invalid")
        day3 = self.tmp / "after_merge.json"
        day3.write_text(json.dumps({
            "claude-code": [{"model": "claude-fable-4", "display_name": "Fable 4", "efforts": ["high"]}],
        }), encoding="utf-8")
        r3 = self.run_check(day3, commit=True, repo=fresh)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        push3 = self.git_out(fresh, "push", "-u", "origin", branch, check=False)
        self.assertEqual(push3.returncode, 0, push3.stderr)
        new_tip = self.git_out(remote, "rev-parse", f"refs/heads/{branch}").stdout.strip()
        self.assertEqual(
            self.git_out(remote, "merge-base", "--is-ancestor", main_after_merge, new_tip, check=False).returncode,
            0,
        )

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
