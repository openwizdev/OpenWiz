import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CHECKER = Path(__file__).with_name("check.py").resolve()
LITERAL = "synthetic-caller-literal-z7"
RUN_CHECKER = """
import runpy
import sys
from pathlib import Path

script, root, base, *args = sys.argv[1:]
sys.path.insert(0, str(Path(script).parent))
main = runpy.run_path(script)["main"]
main.__globals__.update(PUBLIC_ROOT=root, PUBLIC_ANCHOR=base)
raise SystemExit(main(args))
"""


class CallerInputs(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.inputs = Path(temp)
        self.caller = self.inputs / "caller"
        self.caller.mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "--quiet", "--object-format=sha1")
        self.git("config", "user.name", "synthetic-caller")
        self.git("config", "user.email", "synthetic-caller@users.noreply.github.com")
        self.git("commit", "--quiet", "--allow-empty", "-m", "Synthetic root")
        self.root = self.git("rev-parse", "HEAD")
        self.git("commit", "--quiet", "--allow-empty", "-m", "Synthetic base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "core.hooksPath=" + os.devnull, *args],
            cwd=self.caller, env=self.env, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def scan(self, *, message="Clean commit", title="Clean title", body="Clean body"):
        (self.caller / "README.md").write_text("Synthetic caller\n", encoding="utf-8")
        self.git("add", "README.md")
        self.git("commit", "--quiet", "-m", message)
        head = self.git("rev-parse", "HEAD")
        for name, value in (("title", title), ("body", body), ("literals", LITERAL)):
            (self.inputs / name).write_text(value + "\n", encoding="utf-8")

        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", RUN_CHECKER, str(CHECKER),
             self.root, self.base, "--repo", ".", "--git-tree", head,
             "--base", self.base, "--head", head,
             "--title-file", str(self.inputs / "title"),
             "--body-file", str(self.inputs / "body"),
             "--literals", str(self.inputs / "literals"), "--require-literals"],
            cwd=self.caller, env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(result.stderr, "")
        return result.returncode, result.stdout.splitlines()

    def test_clean_caller_and_pull_request_pass(self):
        self.assertEqual(self.scan(), (0, ["literals: used"]))

    def test_caller_commit_literal_is_refused(self):
        self.assertEqual(self.scan(message=LITERAL), (1, ["T3 commit-1:1", "literals: used"]))

    def test_pull_request_title_literal_is_refused(self):
        self.assertEqual(self.scan(title=LITERAL), (1, ["T3 pr-title:1", "literals: used"]))

    def test_pull_request_body_literal_is_refused(self):
        self.assertEqual(self.scan(body=LITERAL), (1, ["T3 pr-body:1", "literals: used"]))


if __name__ == "__main__":
    unittest.main()
