#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


PLANNER = Path(__file__).with_name("plan_paths.py")
WORKFLOW = PLANNER.parents[1] / ".github/workflows/ci.yml"


def plan(event, branch, *paths, cwd=None, planner=PLANNER):
    result = subprocess.run(
        [sys.executable, "-I", str(planner), event, branch, *paths],
        cwd=cwd, capture_output=True, check=True, text=True,
    )
    return json.loads(result.stdout)


class PathPlanTests(unittest.TestCase):
    def test_documentation_skips_test_jobs(self):
        result = plan("pull_request", "main", "docs/adr/0001-example.md")
        self.assertEqual((result["lint"], result["rust"], result["parts"]), (False, False, []))

    def test_driver_runner_checks_both_of_its_consumers(self):
        result = plan("pull_request", "build/example", "ci/driver-tests.py")
        self.assertEqual((result["lint"], result["rust"], result["parts"], result["suites"]),
                         (False, False, [3, 4], ["driver-tests", "kernel-kits"]))

    def test_main_push_only_warms_the_three_cargo_caches(self):
        result = plan("push", "main")
        self.assertEqual(result, {
            "lint": True, "rust": True, "parts": [2], "suites": [], "cache_only": True,
        })


    def test_mixed_changes_select_the_union(self):
        result = plan("pull_request", "main", "ci/rust-tests.sh", "tools/github-app/test.py",
                      "docs/adr/0001-example.md")
        self.assertEqual(result, {
            "lint": False, "rust": True, "parts": [2], "suites": ["github-app"], "cache_only": False,
        })

    def test_shared_test_files_select_every_suite_that_runs_or_imports_them(self):
        cases = (
            ("tools/install/tests/onboard/test_journey.py", True, [], []),
            ("tools/install/tests/journey/test_journey.py", True, [], []),
            ("tools/install/setup/test_github_login.py", True, [2], ["installer"]),
            ("tools/install/tests/setup-onboard-contract/test_contract.py", True, [2], ["installer"]),
            ("tools/install/tests/init/test_init.py", True, [2], ["installer"]),
            ("tools/install/cloudroom/test_cloudroom.py", False, [1, 2], ["helpers", "installer"]),
            ("tools/wizskills/test_install.py", False, [2], ["release-package", "wizskills"]),
            ("kernel/driver-kit/test_kit.py", False, [2, 3, 4], ["driver-tests", "kernel-kits", "live-rig"]),
        )
        for path, rust, parts, suites in cases:
            with self.subTest(path=path):
                self.assertEqual(plan("pull_request", "main", path), {
                    "lint": False, "rust": rust, "parts": parts, "suites": suites, "cache_only": False,
                })

    def test_unlisted_installer_tests_take_the_full_fallback(self):
        extra = "tools/install/tests/example/test_new.py"
        self.assertEqual(plan("pull_request", "main", extra), plan("merge_group", "main"))

    def test_common_source_and_evidence_paths_skip_kernel_kits_while_keeping_all_consumers(self):
        cases = (
            (
                (
                    "crates/cli/src/usage.rs",
                    "crates/core/src/lib.rs",
                    "tests/cli-agent/main.rs",
                    "changes/3494.md",
                    "docs/cli.md",
                    "docs/evidence/3494/red.txt",
                ),
                True, True, [2], ["installer", "release-package"],
            ),
            (
                ("crates/cli/src/agent-catalogue.json",),
                True, True, [2, 4], ["installer", "live-smoke", "release-package"],
            ),
            (
                ("crates/adapters/cloudroom/src/allowlist.rs",),
                True, True, [1, 2], ["helpers", "installer", "release-package"],
            ),
            (
                (
                    "contracts/fixtures/models/settings/case.json",
                    "crates/cli/src/models.rs",
                    "tests/cli-agent/models_settings.rs",
                ),
                True, True, [2], ["installer", "release-package"],
            ),
            (
                ("extensions/chrome/bridge/bridge.py", "extensions/chrome/bridge/test_bridge.py"),
                False, False, [1], ["chrome"],
            ),
            (
                ("tools/memo/memo.py", "tools/memo/test_memo.py"),
                False, True, [2], ["importer"],
            ),
            (
                ("tools/install/setup/github_login.py", "tools/install/setup/test_github_login.py"),
                False, True, [1, 2], ["helpers", "installer", "release-package", "release-proofs"],
            ),
            (
                ("tools/install/setup/setup.py", "tools/install/setup/test_check.py"),
                False, True, [1, 2], ["github-app", "helpers", "installer", "release-package", "release-proofs"],
            ),
            (
                ("tools/install/cloudroom/cloudroom.py", "tools/install/cloudroom/test_cloudroom.py"),
                False, True, [1, 2], ["helpers", "installer", "release-package", "release-proofs"],
            ),
            (
                ("adapters/local/driver", "adapters/local/test_usage.py", "changes/3842.md", "docs/evidence/3842/red.txt"),
                False, True, [2, 4], ["driver-tests", "installer", "release-package"],
            ),
            (
                ("docs/evidence/2227/check_docs.py",),
                False, False, [2], ["installer"],
            ),
            (
                ("docs/evidence/2895/approach.md",),
                False, False, [2], ["live-rig"],
            ),
        )
        full = plan("merge_group", "main")
        for paths, lint, rust, parts, suites in cases:
            with self.subTest(paths=paths):
                selected = plan("pull_request", "main", *paths)
                self.assertNotIn(3, selected["parts"])
                self.assertEqual(selected, {
                    "lint": lint, "rust": rust, "parts": parts, "suites": suites, "cache_only": False,
                })
                self.assertEqual(plan("merge_group", "main", *paths), full)

    def test_unknown_and_ci_paths_run_all_suites(self):
        full = plan("merge_group", "main", "docs/adr/0001-example.md")
        self.assertEqual((full["lint"], full["rust"], full["parts"], len(full["suites"])),
                         (True, True, [1, 2, 3, 4], 12))
        for path in ("unknown.file", ".github/workflows/ci.yml", ".github/actions/setup/action.yml",
                     "ci/paths.yml", "ci/plan_paths.py", "ci/test_plan_paths.py"):
            with self.subTest(path=path):
                self.assertEqual(plan("pull_request", "main", "docs/adr/0001-example.md", path), full)
        self.assertEqual(plan("pull_request", "release-example", "docs/adr/0001-example.md"), full)
        self.assertEqual(plan("push", "release-example"), full)

    def test_bad_or_missing_map_runs_all_suites(self):
        full = plan("merge_group", "main")
        inputs = (None, "{", '{"docs/*":[],"docs/*":[]}', '{"docs/*": ["invented"]}', '{"docs/*":{}}')
        with tempfile.TemporaryDirectory() as temp:
            planner = Path(temp, PLANNER.name)
            shutil.copyfile(PLANNER, planner)
            for contents in inputs:
                with self.subTest(contents=contents):
                    if contents is not None:
                        planner.with_name("paths.yml").write_text(contents, encoding="utf-8")
                    self.assertEqual(
                        plan("pull_request", "main", "docs/adr/example.md", planner=planner), full,
                    )

    def test_merge_tree_uses_its_base_and_keeps_both_rename_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            git(root, "init", "-q", "-b", "main")
            git(root, "config", "user.name", "Synthetic")
            git(root, "config", "user.email", "synthetic@example.com")
            (root / "docs/adr").mkdir(parents=True)
            (root / "unknown.file").write_text("rename fixture\n", encoding="utf-8")
            commit(root)
            git(root, "switch", "-qc", "topic")
            (root / "docs/adr/with\na newline.md").write_text("ADR fixture\n", encoding="utf-8")
            commit(root)
            git(root, "switch", "-q", "main")
            (root / "base-only.file").touch()
            commit(root)
            git(root, "merge", "-q", "--no-ff", "topic")
            self.assertEqual(plan("pull_request", "main", cwd=root)["parts"], [])
            git(root, "switch", "-q", "topic")
            git(root, "mv", "unknown.file", "docs/adr/renamed.md")
            commit(root)
            git(root, "switch", "-q", "main")
            git(root, "merge", "-q", "--no-ff", "topic")
            self.assertEqual(plan("pull_request", "main", cwd=root)["parts"], [1, 2, 3, 4])

    def test_unavailable_diff_and_empty_diff_run_all_suites(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(plan("pull_request", "main", cwd=root)["parts"], [1, 2, 3, 4])
            git(root, "init", "-q")
            git(root, "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.com",
                "commit", "-q", "--allow-empty", "-m", "base")
            git(root, "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.com",
                "commit", "-q", "--allow-empty", "-m", "empty")
            self.assertEqual(plan("pull_request", "main", cwd=root)["parts"], [1, 2, 3, 4])


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, capture_output=True, check=True)


def commit(root):
    git(root, "add", "--all")
    git(root, "commit", "-qm", "fixture")


def run_gate(event, branch, selection, results, draft=False):
    block = WORKFLOW.read_text(encoding="utf-8").split("      - name: Every job passed\n", 1)[1]
    block = block.split("        run: |\n", 1)[1].split("\n\n", 1)[0]
    script = "\n".join(line[10:] for line in block.splitlines())
    env = dict(os.environ, DRAFT=str(draft).lower(), EVENT=event, REF=f"refs/heads/{branch}",
               SELECTION=json.dumps(selection) if selection else "",
               NEEDS=json.dumps({job: {"result": status} for job, status in results.items()}))
    return subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script],
                          env=env, text=True, capture_output=True)


class RequiredCheckTests(unittest.TestCase):
    def test_pull_request_accepts_only_planned_skips(self):
        selected = plan("pull_request", "main", "tools/github-app/test.py")
        results = {"plan": "success", "lint": "skipped", "rust": "skipped", "release": "success",
                   "owned-paths": "success", "line-budget": "success"}
        passed = run_gate("pull_request", "main", selected, results)
        self.assertEqual((passed.returncode, passed.stdout.strip()), (0, "ci: all planned jobs passed"))
        for job, bad in (("release", "skipped"), ("plan", "failure"), ("owned-paths", "cancelled"),
                         ("line-budget", "failure"), ("lint", "failure")):
            with self.subTest(job=job):
                failed = run_gate("pull_request", "main", selected, dict(results, **{job: bad}))
                self.assertEqual(failed.returncode, 1)
                self.assertIn(f"{job}: {bad}", failed.stderr)
        self.assertEqual(run_gate("pull_request", "main", None, results).returncode, 1)
        self.assertEqual(run_gate("pull_request", "main", selected, results, draft=True).returncode, 1)

    def test_merge_queue_checks_cannot_use_a_scoped_plan(self):
        scoped = plan("pull_request", "main", "docs/adr/example.md")
        results = {"plan": "success", "lint": "skipped", "rust": "skipped", "release": "skipped",
                   "line-budget": "success", "owned-paths": "skipped"}
        self.assertEqual(run_gate("merge_group", "main", scoped, results).returncode, 1)
        full = plan("merge_group", "main")
        results.update(lint="success", rust="success", release="success")
        self.assertEqual(run_gate("merge_group", "main", full, results).returncode, 0)
        results["release"] = "skipped"
        self.assertEqual(run_gate("merge_group", "main", full, results).returncode, 1)

    def test_cache_only_push_accepts_skipped_line_budget(self):
        selected = plan("push", "main")
        results = {"plan": "success", "lint": "success", "rust": "success", "release": "success",
                   "owned-paths": "skipped", "line-budget": "skipped"}
        self.assertEqual(run_gate("push", "main", selected, results).returncode, 0)
        results["rust"] = "cancelled"
        self.assertEqual(run_gate("push", "main", selected, results).returncode, 1)


if __name__ == "__main__":
    unittest.main()
