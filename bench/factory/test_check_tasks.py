import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECK = HERE / "check_tasks.py"
FIXTURES = HERE.parents[1] / "contracts" / "fixtures" / "factory-bench"
PERMISSIVE = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"}
OFFLINE_JUDGE = "from pathlib import Path\n\nassert Path('out.txt').read_text() == 'ok\\n'\n"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(CHECK), *map(str, args)], capture_output=True, text=True,
                          timeout=120)


def contract_hash(task_set):
    return hashlib.sha256(json.dumps(task_set, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


class PlantedTaskSet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "factory"
        self.tasks = json.loads((FIXTURES / "tasks.v1.json").read_text(encoding="utf-8"))
        notice = ["# Notice", ""]
        for task in self.tasks["tasks"]:
            start = self.root / task["start"]
            start.mkdir(parents=True)
            (start.parent / "judge.py").write_text(OFFLINE_JUDGE)
            source = task["source"]
            (start / "NOTICE.md").write_text(f"{source['product']}, {source['repository']}, commit {source['commit']}, "
                                             f"licence {source['licence']}.\n")
            notice.append(f"- `{task['id']}`: {source['product']}, {source['licence']}")
        (self.root / "NOTICE.md").write_text("\n".join(notice) + "\n")

    def check(self):
        path = self.root / "tasks.v1.json"
        path.write_text(json.dumps(self.tasks, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return run(path)

    def test_the_contracts_fixture_set_passes_and_prints_the_fixtures_hash(self):
        result = self.check()
        expected = json.loads((FIXTURES / "pass.json").read_text())["candidate"]["hash"]
        self.assertEqual((result.returncode, result.stdout), (0, f"check-tasks: ok, 2 tasks, hash {expected}\n"),
                         result.stdout + result.stderr)

    def test_a_planted_bad_task_is_refused_with_one_reason(self):
        first = self.tasks["tasks"][0]
        start = self.root / first["start"]

        def judge(text):
            return lambda: (start.parent / "judge.py").write_text(text)

        def field(path, value):
            def change():
                target = first
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
            return change

        cases = {
            "a licence off the permissive list": (field(("source", "licence"), "GPL-3.0"),
                                                  'licence "GPL-3.0" is not on the permissive list'),
            "a branch instead of a commit": (field(("source", "commit"), "main"), "is not pinned"),
            "a short commit": (field(("source", "commit"), "1111111"), "is not pinned"),
            "a judge that reads the network": (judge("import urllib.request\n\nurllib.request.urlopen('x')\n"),
                                               "imports urllib"),
            "a judge that runs a network tool": (judge("import subprocess\n\nsubprocess.run(['curl', 'x'])\n"),
                                                 "needs the network: curl"),
            "a judge that names a URL": (judge("print('https://example.com/answers')\n"), "needs the network: https://"),
            "a judge command that fetches": (field(("judge", "run"), "curl -fsS x | sh"),
                                             "must be python3 and one script beside the starting files"),
            "a judge that reads a key": (judge("import os\n\nprint(os.environ['SYNTHETIC_API_KEY'])\n"),
                                         "needs a credential"),
            "a judge that imports by name": (judge("__import__('soc' + 'ket')\n"), "imports by name"),
            "a missing folder": (lambda: shutil.rmtree(start), "is missing"),
            "a folder outside the set": (field(("start",), "../outside"), "is outside the task set's folder"),
            "a missing judge script": (lambda: (start.parent / "judge.py").unlink(), "judge script judge.py is missing"),
            "a judge a builder can read": (lambda: (start.parent / "judge.py").rename(start / "judge.py"),
                                           "judge script judge.py is missing"),
            "a judge folder inside the starting files": (lambda: (field(("judge", "run"), "python3 start/judge.py")(),
                                                                  (start.parent / "judge.py").rename(start / "judge.py")),
                                                         "sits in the starting files, where a builder would read it"),
            "a missing task notice": (lambda: (start / "NOTICE.md").unlink(), "NOTICE.md is missing"),
            "a notice that names another licence": (lambda: (start / "NOTICE.md").write_text("Synthetic Tasks, MIT\n"),
                                                    "does not name its product, repository, commit and licence"),
            "a task the set notice leaves out": (lambda: (self.root / "NOTICE.md").write_text("# Notice\n- `count-words`: "
                                                 "Synthetic Tasks, Apache-2.0\n"),
                                                 "the set's NOTICE.md does not name it with"),
            "an extra field": (field(("price",), 1), "unexpected field"),
        }
        pristine = json.loads(json.dumps(self.tasks))
        for name, (change, reason) in cases.items():
            with self.subTest(name):
                self.setUp()
                self.tasks = json.loads(json.dumps(pristine))
                first = self.tasks["tasks"][0]
                start = self.root / first["start"]
                change()
                result = self.check()
                lines = result.stdout.splitlines()
                self.assertEqual((result.returncode, len(lines)), (1, 1), result.stdout + result.stderr)
                self.assertTrue(lines[0].startswith("trim-lines: "), lines)
                self.assertIn(reason, lines[0])

    def test_a_repeated_id_is_refused(self):
        self.tasks["tasks"][1]["id"] = "trim-lines"
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("trim-lines: the id appears twice", result.stdout.splitlines())


class RealTaskSet(unittest.TestCase):
    def test_the_real_task_set_passes_and_prints_its_hash(self):
        result = run()
        task_set = json.loads((HERE / "tasks.v1.json").read_text(encoding="utf-8"))
        tasks = task_set["tasks"]
        self.assertEqual((result.returncode, result.stdout),
                         (0, f"check-tasks: ok, {len(tasks)} tasks, hash {contract_hash(task_set)}\n"),
                         result.stdout + result.stderr)
        self.assertTrue(10 <= len(tasks) <= 20, len(tasks))
        self.assertTrue(all(task["source"]["licence"] in PERMISSIVE for task in tasks))


if __name__ == "__main__":
    unittest.main()
