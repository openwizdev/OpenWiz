import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).with_name("compare.py")
DATA = TOOL.parents[2] / "contracts/fixtures/head-to-head"
LINK = "https://example.com/results"
FLAGS = ["--link", LINK, "--results-commit", "b" * 40]


class Comparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.files = [Path(temp.name) / ("- ' " + name) for name in ("single", "fleet")]
        for path, arm in zip(self.files, ("single", "fleet")):
            path.write_bytes((DATA / (arm + ".json")).read_bytes())
        self.arm = json.loads(self.files[1].read_bytes())

    def invoke(self, *args):
        return subprocess.run([sys.executable, "-I", TOOL, *args], text=True,
                              capture_output=True, timeout=5)

    def report(self):
        self.files[1].write_text(json.dumps(self.arm))
        result = self.invoke(*FLAGS, "--", *self.files)
        self.assertEqual(result.returncode, 0, "expected a local comparison")
        self.assertNotRegex(result.stdout.lower(), "saved|cheaper|faster")
        return json.loads(result.stdout)

    def refused(self, *args):
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("error:", result.stderr)

    def test_receipt(self):
        # comment-ok: catches: swapping arms, counting failures or averaging totals across runs.
        report = self.report()
        self.assertEqual(report["results_commit"], "b" * 40)
        self.assertEqual(report["link"], LINK)
        self.assertIn("median", report["method"])
        self.assertEqual(report["metrics"], {
            "passes": "single: 1 · fleet: 2",
            "wall_minutes": "single: 6.5 · fleet: 7.5",
            "tokens": "single: 130 · fleet: 143",
            "attempts": "single: 13 · fleet: 26",
        })
        self.assertEqual(report.get("tasks"), {"compared": 13, "total": 13})

    def test_left_out_tasks(self):
        # comment-ok: catches: 13 passes against 1 merged task reading as an even result on the whole set.
        single = json.loads(self.files[0].read_bytes())
        for row in single["tasks"]:
            row["result"] = "pass"
        self.files[0].write_text(json.dumps(single))
        for row in self.arm["tasks"][1:]:
            row.update(result="unproved: not merged", attempts=0, wall_minutes=0, tokens=0)
        self.arm["tasks"][0]["result"] = "pass"
        report = self.report()
        self.assertEqual(report["metrics"]["passes"], "single: 1 · fleet: 1")
        self.assertEqual(report.get("tasks"), {"compared": 1, "total": 13})

    def test_coverage(self):
        # comment-ok: catches: a dropped row becoming a zero or two incomplete runs looking complete.
        self.arm["tasks"].pop()
        for path in self.files[::-1]:
            path.write_text(json.dumps(self.arm))
            report = self.report()
            self.assertEqual(report.get("tasks"), {"compared": 0, "total": 13})
            for value in report["metrics"].values():
                self.assertIn("unknown: missing task", value)

    def test_figures(self):
        # comment-ok: catches: losing other metrics when one measure is absent, invalid or a zero token placeholder.
        row = self.arm["tasks"][0]
        for field in ("tokens", "wall_minutes"):
            old = row.pop(field)
            for bad in ("absent", None, -1, True) + ((0,) if field == "tokens" else ()):
                if bad != "absent":
                    row[field] = bad
                metrics = self.report()["metrics"]
                self.assertIn("unknown:", metrics[field], f"{field} {bad}")
                self.assertEqual(metrics["passes"], "single: 1 · fleet: 2")
            row[field] = old

    def test_pairing(self):
        # comment-ok: catches: positional joins, zero attempts included, wrong even median.
        self.arm["tasks"][-1]["attempts"] = 0
        metrics = self.report()["metrics"]
        self.assertEqual(metrics["passes"], "single: 0 · fleet: 1")
        self.assertEqual(metrics["wall_minutes"], "single: 7.0 · fleet: 8.0")
        for row in self.arm["tasks"]:
            row["attempts"] = 0
        report = self.report()
        self.assertIn("unknown: no paired attempts", report["metrics"]["attempts"])
        self.assertEqual(report.get("tasks"), {"compared": 0, "total": 13})
        self.arm["tasks"].clear()
        self.assertIn("unknown:", self.report()["metrics"]["attempts"])

    def test_refusals(self):
        # comment-ok: catches: duplicate IDs or changed caps accepted and absent provenance.
        self.refused(*self.files, *FLAGS[:2])
        self.refused(*self.files, *FLAGS[2:])
        self.refused(*self.files, *FLAGS[:-1], "a" * 39)
        self.refused(*self.files, *FLAGS, "--link", LINK + "/faster")
        self.arm["tasks"].append(self.arm["tasks"][0])
        self.files[1].write_text(json.dumps(self.arm))
        self.refused(*self.files, *FLAGS)
        self.arm["tasks"].pop()
        self.arm["hash"] = "0" * 64
        for path in self.files[::-1]:
            path.write_text(json.dumps(self.arm))
            self.refused(*self.files, *FLAGS)

    def test_retry(self):
        # comment-ok: catches: emitting partial output or changing files after failed reads.
        first, second = self.files
        original = first.read_bytes()
        other = first.parent / "other"
        other.write_bytes(b"keep")
        second.unlink()
        self.refused(*self.files, *FLAGS)
        second.write_bytes(b"{")
        self.refused(*self.files, *FLAGS)
        self.report()
        self.assertEqual(first.read_bytes(), original)
        self.assertEqual(other.read_bytes(), b"keep")

    def test_local(self):
        # comment-ok: catches: a network dependency even on an unexercised path.
        self.assertTrue(TOOL.is_file())
        tree = ast.parse(TOOL.read_text())
        modules = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        modules.update(n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom))
        self.assertFalse(modules - {"argparse", "hashlib", "json", "math", "pathlib",
                                    "re", "statistics"})


if __name__ == "__main__":
    unittest.main()
