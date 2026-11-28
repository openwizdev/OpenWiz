from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


VERIFIER = Path(__file__).resolve().parents[2] / "verify_bootstrap.py"
ENTRY = Path("tools/install/install")
REFUSAL = "fetch integrity refused: Install bootstrap: tools/install/install\n"


def git(path, *args):
    return subprocess.run(
        ["git", "-C", str(path), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


class BootstrapTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        source = root / "source"
        source.mkdir()
        git(source, "init", "--quiet", "--template=")
        git(source, "config", "user.name", "Synthetic Fixture")
        git(source, "config", "user.email", "fixture@example.com")
        entry = source / ENTRY
        entry.parent.mkdir(parents=True)
        entry.write_text('#!/bin/sh\nprintf ran > "$1"\n')
        entry.chmod(0o755)
        (source / "entry-link").symlink_to(ENTRY)
        (source / "data").write_text("synthetic fixture\n")
        git(source, "add", ".")
        git(source, "commit", "--quiet", "-m", "Synthetic installer")
        self.other_commit = git(source, "rev-parse", "HEAD")
        git(source, "commit", "--quiet", "--allow-empty", "-m", "Synthetic pin")
        self.commit = git(source, "rev-parse", "HEAD")
        self.tree = git(source, "rev-parse", "HEAD^{tree}")
        self.checkout = root / "staged checkout"
        git(source, "clone", "--quiet", "--no-local", ".", str(self.checkout))
        self.marker = root / "ran"

    def verify(self, commit=None, tree=None):
        return subprocess.run(
            [sys.executable, "-I", str(VERIFIER), str(self.checkout),
             self.commit if commit is None else commit, self.tree if tree is None else tree],
            capture_output=True, text=True,
        )

    def run_if_verified(self, result):
        if result.returncode == 0:
            subprocess.run([str(self.checkout / ENTRY), str(self.marker)], check=True)

    def assert_refused(self, **pins):
        result = self.verify(**pins)
        self.run_if_verified(result)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", REFUSAL))
        self.assertFalse(self.marker.exists())

    def test_valid_checkout_leaves_execution_to_caller(self):
        result = self.verify()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse(self.marker.exists())
        self.run_if_verified(result)
        self.assertEqual(self.marker.read_text(), "ran")

    def test_wrong_commit_with_matching_tree(self):
        self.assert_refused(commit=self.other_commit)

    def test_wrong_tree_with_matching_commit(self):
        self.assert_refused(tree="4b825dc642cb6eb9a060e54bf8d69288fbee4904")

    def test_modified_working_file(self):
        with (self.checkout / ENTRY).open("a") as entry:
            entry.write("# Changed after checkout\n")
        self.assert_refused()

    def test_untracked_file(self):
        (self.checkout / "extra").write_text("synthetic\n")
        self.assert_refused()

    def test_modified_mode(self):
        (self.checkout / "data").chmod(0o755)
        self.assert_refused()

    def test_missing_working_file(self):
        (self.checkout / "entry-link").unlink()
        self.assert_refused()

    def test_modified_symlink(self):
        link = self.checkout / "entry-link"
        link.unlink()
        link.symlink_to("different")
        self.assert_refused()

    def test_short_pin(self):
        self.assert_refused(commit=self.commit[:12])

    def test_unreadable_checkout(self):
        self.checkout = self.checkout.parent / "missing"
        result = self.verify()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", REFUSAL))


if __name__ == "__main__":
    unittest.main()
