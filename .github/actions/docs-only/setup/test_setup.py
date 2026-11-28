import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
ACTION = HERE / "action.yml"
PREPARE = HERE / "prepare-tools.sh"


def write_exec(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def clean_path_without_zsh(bin_dir: Path) -> str:
    if shutil.which("zsh") is None:
        return f"{bin_dir}:{os.environ['PATH']}"
    tools = [
        "awk", "bash", "cat", "chmod", "date", "dirname", "env", "grep",
        "mkdir", "mktemp", "rm", "sed", "sh", "sleep", "tr", "uname",
    ]
    for name in tools:
        target = shutil.which(name)
        if target and not (bin_dir / name).exists():
            (bin_dir / name).symlink_to(target)
    return str(bin_dir)


class SetupActionTest(unittest.TestCase):
    def make_harness(
        self,
        *,
        rust_installed: bool = False,
        rust_components_installed: tuple[str, ...] = (),
        zsh_installed: bool = False,
        sleep_seconds: float = 0.0,
        fail_task: str = "",
    ):
        tmp = Path(tempfile.mkdtemp(prefix="test-setup-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        fake_bin = tmp / "bin"
        fake_bin.mkdir()
        pinned_py_bin = tmp / "pinned-python" / "bin"
        pinned_py_bin.mkdir(parents=True)
        workspace = tmp / "workspace"
        (workspace / "tools" / "wizskills").mkdir(parents=True)
        github_path = tmp / "github_path"
        github_path.write_text("")
        events_file = tmp / "events.jsonl"

        write_exec(
            pinned_py_bin / "python3",
            f'''#!{sys.executable}
import json, os, pathlib, sys, time
events = pathlib.Path(os.environ["EVENTS_FILE"])
start = time.monotonic()
if float(os.environ.get("FAKE_SLEEP", "0")) > 0:
    time.sleep(float(os.environ["FAKE_SLEEP"]))
if os.environ.get("FAIL_TASK") == "wizskills":
    sys.stderr.write("wizskills failed\\n")
    sys.exit(23)
with events.open("a") as out:
    out.write(json.dumps({{
        "task": "wizskills",
        "args": sys.argv[1:],
        "python": str(pathlib.Path(__file__).resolve()),
        "start": start,
        "end": time.monotonic(),
    }}) + "\\n")
''',
        )

        python_sh = tmp / "python.sh"
        write_exec(
            python_sh,
            f'''#!/bin/sh
set -eu
"{sys.executable}" - <<'PY'
import json, os, pathlib, sys, time
start = time.monotonic()
if os.environ.get("FAIL_TASK") == "python":
    sys.stderr.write("python failed\\n")
    sys.exit(21)
with open(os.environ["GITHUB_PATH"], "a") as gp:
    gp.write(os.environ["PINNED_PY_BIN"] + "\\n")
with open(os.environ["EVENTS_FILE"], "a") as out:
    out.write(json.dumps({{"task": "python", "start": start, "end": time.monotonic()}}) + "\\n")
PY
''',
        )

        installed_toolchains = "1.99.1-x86_64-unknown-linux-gnu (default)\n" if rust_installed else "1.80.0-x86_64-unknown-linux-gnu\n"
        installed_comps = "".join(f"{c}-x86_64-unknown-linux-gnu\n" for c in rust_components_installed)
        write_exec(
            fake_bin / "rustup",
            f'''#!{sys.executable}
import json, os, pathlib, sys, time
args = sys.argv[1:]
events = pathlib.Path(os.environ["EVENTS_FILE"])
start = time.monotonic()
if args[:2] == ["toolchain", "list"]:
    sys.stdout.write({installed_toolchains!r})
    sys.exit(0)
if args[:2] == ["component", "list"]:
    sys.stdout.write({installed_comps!r})
    sys.exit(0)
if args[:2] == ["toolchain", "install"]:
    if float(os.environ.get("FAKE_SLEEP", "0")) > 0:
        time.sleep(float(os.environ["FAKE_SLEEP"]))
    if os.environ.get("FAIL_TASK") == "rust":
        sys.stderr.write("rustup failed\\n")
        sys.exit(22)
with events.open("a") as out:
    out.write(json.dumps({{"task": "rustup", "args": args, "start": start, "end": time.monotonic()}}) + "\\n")
''',
        )

        write_exec(
            fake_bin / "sudo",
            f'''#!{sys.executable}
import json, os, pathlib, sys, time
events = pathlib.Path(os.environ["EVENTS_FILE"])
start = time.monotonic()
if float(os.environ.get("FAKE_SLEEP", "0")) > 0:
    time.sleep(float(os.environ["FAKE_SLEEP"]))
if os.environ.get("FAIL_TASK") == "zsh":
    sys.stderr.write("apt failed\\n")
    sys.exit(24)
with events.open("a") as out:
    out.write(json.dumps({{"task": "sudo", "args": sys.argv[1:], "start": start, "end": time.monotonic()}}) + "\\n")
''',
        )

        if zsh_installed:
            write_exec(fake_bin / "zsh", "#!/bin/sh\nexit 0\n")

        path_env = f"{fake_bin}:{os.environ['PATH']}" if zsh_installed else clean_path_without_zsh(fake_bin)
        env = {
            "PATH": path_env,
            "HOME": str(tmp),
            "GITHUB_PATH": str(github_path),
            "EVENTS_FILE": str(events_file),
            "PINNED_PY_BIN": str(pinned_py_bin),
            "PYTHON_SCRIPT": str(python_sh),
            "PIN": "1.99.1",
            "RUST_COMPONENTS": "rustfmt,clippy",
            "WITH_PYTHON": "true",
            "WITH_ZSH": "true",
            "WITH_WIZSKILLS": "true",
            "FAKE_SLEEP": str(sleep_seconds),
            "FAIL_TASK": fail_task,
        }
        return workspace, env, events_file, github_path, pinned_py_bin

    def run_prepare(self, workspace: Path, env: dict[str, str]):
        self.assertTrue(PREPARE.is_file(), f"missing {PREPARE}")
        t0 = time.monotonic()
        result = subprocess.run(
            ["bash", str(PREPARE)],
            cwd=workspace,
            env=env,
            capture_output=True,
            text=True,
        )
        elapsed = time.monotonic() - t0
        events_path = Path(env["EVENTS_FILE"])
        events = (
            [json.loads(line) for line in events_path.read_text().splitlines() if line.strip()]
            if events_path.exists()
            else []
        )
        return result, events, elapsed

    def test_action_contract_keeps_pins_and_uses_prepare_script(self):
        text = ACTION.read_text()
        for required in [
            "actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9",
            "actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1",
            "${{ inputs.cache }}-${{ runner.os }}-${{ inputs.rust-version }}-${{ hashFiles('Cargo.lock') }}-${{ github.sha }}",
            "rust-components:",
            "with-node:",
            "with-python:",
            "with-zsh:",
            "with-wizskills:",
            "prepare-tools.sh",
        ]:
            self.assertIn(required, text)

    def test_tools_run_concurrently_and_publish_pinned_python(self):
        workspace, env, _, github_path, pinned_py_bin = self.make_harness(sleep_seconds=0.35)
        result, events, elapsed = self.run_prepare(workspace, env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(elapsed, 0.95, f"expected parallel execution, took {elapsed:.2f}s")
        tasks = [e["task"] for e in events]
        self.assertIn("python", tasks)
        self.assertIn("wizskills", tasks)
        self.assertIn("rustup", tasks)
        self.assertIn("sudo", tasks)
        wiz = next(e for e in events if e["task"] == "wizskills")
        self.assertEqual(wiz["python"], str((pinned_py_bin / "python3").resolve()))
        self.assertEqual(wiz["args"], ["-I", "tools/wizskills/install.py"])
        self.assertIn(str(pinned_py_bin), github_path.read_text().splitlines())
        sudo_calls = [e["args"] for e in events if e["task"] == "sudo"]
        self.assertTrue(any("Acquire::Languages=none" in a for args in sudo_calls for a in args))
        self.assertTrue(any("--no-install-recommends" in args for args in sudo_calls))
        self.assertTrue(any("NEEDRESTART_MODE=l" in args for args in sudo_calls))

    def test_skips_rustup_install_when_toolchain_and_components_exist(self):
        workspace, env, _, _, _ = self.make_harness(
            rust_installed=True,
            rust_components_installed=("rustfmt", "clippy"),
            zsh_installed=True,
        )
        result, events, _ = self.run_prepare(workspace, env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rust_calls = [e["args"] for e in events if e["task"] == "rustup"]
        self.assertEqual(rust_calls, [["default", "1.99.1"]])
        self.assertEqual([e for e in events if e["task"] == "sudo"], [])

    def test_optional_flags_skip_disabled_tools_and_empty_components(self):
        workspace, env, _, github_path, _ = self.make_harness()
        env["WITH_PYTHON"] = "false"
        env["WITH_WIZSKILLS"] = "false"
        env["WITH_ZSH"] = "false"
        env["RUST_COMPONENTS"] = ""
        result, events, _ = self.run_prepare(workspace, env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([e for e in events if e["task"] in {"python", "wizskills", "sudo"}], [])
        rust_calls = [e["args"] for e in events if e["task"] == "rustup"]
        self.assertEqual(
            rust_calls,
            [
                ["toolchain", "install", "1.99.1", "--profile", "minimal", "--no-self-update"],
                ["default", "1.99.1"],
            ],
        )
        self.assertEqual(github_path.read_text(), "")

    def test_any_failing_branch_fails_closed_without_mutating_github_path(self):
        for failing in ("python", "wizskills", "rust", "zsh"):
            with self.subTest(failing=failing):
                workspace, env, _, github_path, _ = self.make_harness(fail_task=failing)
                result, _, _ = self.run_prepare(workspace, env)
                self.assertNotEqual(result.returncode, 0, f"{failing} failure must fail closed")
                self.assertEqual(github_path.read_text(), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
