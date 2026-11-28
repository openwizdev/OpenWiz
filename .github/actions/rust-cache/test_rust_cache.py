import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MTIMES = ROOT / ".github/actions/docs-only/cargo-mtimes.py"
PRUNE = ROOT / ".github/actions/rust-cache/prune.py"
SETUP_ACTION = ROOT / ".github/actions/docs-only/setup/action.yml"
SAVE_ACTION = ROOT / ".github/actions/rust-cache/save/action.yml"
BUILD_ONCE_ACTION = ROOT / ".github/actions/rust-cache/build-once/action.yml"


def run_cmd(argv, *, cwd=ROOT, env=None):
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


class CargoMtimesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="openwiz-mtimes-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def make_repo(self):
        repo = self.tmp / "repo"
        (repo / "crates/demo/src").mkdir(parents=True)
        (repo / "Cargo.toml").write_text('[workspace]\nresolver = "3"\nmembers = ["crates/demo"]\n')
        (repo / "crates/demo/Cargo.toml").write_text(
            '[package]\nname = "demo"\nversion = "0.0.1"\nedition = "2024"\n'
        )
        (repo / "crates/demo/src/lib.rs").write_text("pub fn answer() -> u32 { 42 }\n")
        (repo / ".gitignore").write_text("target/\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        for args in (
            ["git", "init", "-q", "-b", "main"],
            ["git", "-c", "user.name=Synthetic", "-c", "user.email=syn@example.invalid", "add", "-A"],
            ["git", "-c", "user.name=Synthetic", "-c", "user.email=syn@example.invalid",
             "-c", "commit.gpgsign=false", "commit", "-q", "-m", "init"],
        ):
            r = run_cmd(args, cwd=repo, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
        return repo, env

    def test_restores_mtimes_for_unchanged_blobs_so_cargo_skips_rebuild(self):
        self.assertTrue(MTIMES.is_file(), f"missing {MTIMES}")
        repo, env = self.make_repo()
        r = run_cmd([sys.executable, "-I", str(MTIMES)], cwd=repo, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        b1 = run_cmd(["cargo", "build", "-v", "--offline"], cwd=repo, env=env)
        self.assertEqual(b1.returncode, 0, b1.stderr)
        self.assertIn("Compiling demo", b1.stderr)

        lib = repo / "crates/demo/src/lib.rs"
        future = lib.stat().st_mtime + 120
        os.utime(lib, (future, future))

        r2 = run_cmd([sys.executable, "-I", str(MTIMES)], cwd=repo, env=env)
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        b2 = run_cmd(["cargo", "build", "-v", "--offline"], cwd=repo, env=env)
        self.assertEqual(b2.returncode, 0, b2.stderr)
        self.assertIn("Fresh demo", b2.stderr)
        self.assertNotIn("Compiling demo", b2.stderr)

    def test_modified_dirty_and_corrupt_manifest_always_rebuild(self):
        self.assertTrue(MTIMES.is_file(), f"missing {MTIMES}")
        repo, env = self.make_repo()
        run_cmd([sys.executable, "-I", str(MTIMES)], cwd=repo, env=env)
        self.assertEqual(run_cmd(["cargo", "build", "--offline"], cwd=repo, env=env).returncode, 0)

        lib = repo / "crates/demo/src/lib.rs"
        lib.write_text("pub fn answer() -> u32 { 43 }\n")
        future = lib.stat().st_mtime + 120
        os.utime(lib, (future, future))
        r_dirty = run_cmd([sys.executable, "-I", str(MTIMES)], cwd=repo, env=env)
        self.assertEqual(r_dirty.returncode, 0, r_dirty.stderr)
        b_dirty = run_cmd(["cargo", "build", "-v", "--offline"], cwd=repo, env=env)
        self.assertIn("Compiling demo", b_dirty.stderr)

        run_cmd(["git", "-c", "user.name=Synthetic", "-c", "user.email=syn@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-q", "-am", "bump"], cwd=repo, env=env)
        future2 = lib.stat().st_mtime + 240
        os.utime(lib, (future2, future2))
        r_new = run_cmd([sys.executable, "-I", str(MTIMES)], cwd=repo, env=env)
        self.assertEqual(r_new.returncode, 0, r_new.stderr)
        b_new = run_cmd(["cargo", "build", "-v", "--offline"], cwd=repo, env=env)
        self.assertIn("Compiling demo", b_new.stderr)

        (repo / "target/.openwiz-mtimes.json").write_text("{corrupt")
        r_corrupt = run_cmd([sys.executable, "-I", str(MTIMES)], cwd=repo, env=env)
        self.assertEqual(r_corrupt.returncode, 0, r_corrupt.stderr)
        parsed = json.loads((repo / "target/.openwiz-mtimes.json").read_text())
        self.assertEqual(parsed["version"], 1)


class PruneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="openwiz-prune-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_prunes_stale_test_binaries_while_keeping_live_and_rlibs(self):
        self.assertTrue(PRUNE.is_file(), f"missing {PRUNE}")
        deps = self.tmp / "target/debug/deps"
        deps.mkdir(parents=True)
        old_bin = deps / "proof-1111111111111111"
        old_d = deps / "proof-1111111111111111.d"
        live_bin = deps / "proof-2222222222222222"
        live_d = deps / "proof-2222222222222222.d"
        rlib = deps / "libserde-3333333333333333.rlib"
        for p in (old_bin, old_d, live_bin, live_d, rlib):
            p.write_bytes(b"x" * 1024)
        os.utime(old_bin, (1_700_000_000, 1_700_000_000))
        os.utime(live_bin, (1_700_000_500, 1_700_000_500))

        r = run_cmd([sys.executable, "-I", str(PRUNE), "--target", str(self.tmp / "target"),
                     "--keep", str(live_bin)])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(old_bin.exists())
        self.assertFalse(old_d.exists())
        self.assertTrue(live_bin.exists())
        self.assertTrue(live_d.exists())
        self.assertTrue(rlib.exists())

        older_fleet = deps / "fleet-aaaaaaaaaaaaaaaa"
        newer_fleet = deps / "fleet-bbbbbbbbbbbbbbbb"
        older_fleet.write_bytes(b"a" * 512)
        newer_fleet.write_bytes(b"b" * 512)
        os.utime(older_fleet, (1_700_000_100, 1_700_000_100))
        os.utime(newer_fleet, (1_700_000_900, 1_700_000_900))
        r2 = run_cmd([sys.executable, "-I", str(PRUNE), "--target", str(self.tmp / "target")])
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertFalse(older_fleet.exists())
        self.assertTrue(newer_fleet.exists())


class ActionsContractTest(unittest.TestCase):
    def test_setup_action_drops_zsh_skips_unused_tools_and_restores_mtimes(self):
        text = SETUP_ACTION.read_text()
        self.assertNotIn("apt-get install", text)
        self.assertNotIn("zsh", text)
        self.assertIn("cargo-mtimes.py", text)
        self.assertIn("prune.py", text)
        self.assertIn("55cc8345863c7cc4c66a329aec7e433d2d1c52a9", text)
        self.assertIn("hashFiles('Cargo.lock')", text)
        self.assertIn("rust-components:", text)
        self.assertIn("install-node:", text)
        self.assertIn("install-wizskills:", text)

    def test_rust_cache_save_action_covers_push_and_merge_group(self):
        self.assertTrue(SAVE_ACTION.is_file(), f"missing {SAVE_ACTION}")
        text = SAVE_ACTION.read_text()
        self.assertIn("github.event_name == 'push'", text)
        self.assertIn("github.event_name == 'merge_group'", text)
        self.assertIn("prune.py", text)
        self.assertIn("cargo-mtimes.py", text)
        self.assertIn("actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9", text)
        self.assertIn("hashFiles('Cargo.lock')", text)

    def test_build_once_action_shares_build_between_clippy_and_tests_without_redundant_builds(self):
        self.assertTrue(BUILD_ONCE_ACTION.is_file(), f"missing {BUILD_ONCE_ACTION}")
        text = BUILD_ONCE_ACTION.read_text()
        self.assertIn("cargo fmt --check", text)
        self.assertIn("cargo clippy --workspace --all-targets --locked -- -D warnings", text)
        self.assertIn("cargo test --workspace --exclude openwiz-tests --locked", text)
        self.assertIn("ci/rust-tests.sh --targets-only", text)
        self.assertNotIn("cargo build --workspace --locked", text)


if __name__ == "__main__":
    unittest.main()
