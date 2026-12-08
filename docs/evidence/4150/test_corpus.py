import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "tests/fixtures/egress-audit"
FAMILIES = {
    "rust-http", "rust-socket", "python-urllib", "python-http-client",
    "curl", "wget", "gh-api", "git-clone", "git-fetch", "subprocess-argv",
}


class Corpus(unittest.TestCase):
    def expectations(self):
        manifest = ROOT / "README.md"
        self.assertTrue(manifest.is_file(), "the hand-written call expectations are missing")
        blocks = re.findall(r"^```json\n(.*?)^```$", manifest.read_text(encoding="utf-8"),
                            flags=re.M | re.S)
        self.assertEqual(len(blocks), 1, "one expectation ledger")
        return json.loads(blocks[0])

    def test_calls_and_controls_point_at_source(self):
        expected = self.expectations()
        calls = expected["calls"]
        controls = expected["controls"]
        self.assertEqual({row["family"] for row in calls}, FAMILIES)
        self.assertEqual({row["kind"] for row in controls}, {"comment", "string", "local"})
        sites = [(row["path"], row["line"]) for row in calls + controls]
        self.assertEqual(len(sites), len(set(sites)), "each marked line has one purpose")
        sources = ROOT / "sources"
        files = {file.relative_to(sources).as_posix() for file in sources.rglob("*") if file.is_file()}
        self.assertEqual(files, {path for path, _ in sites})
        for row in calls + controls:
            with self.subTest(path=row["path"], line=row["line"]):
                lines = (sources / row["path"]).read_text(encoding="utf-8").splitlines()
                self.assertTrue(1 <= row["line"] <= len(lines))
                self.assertEqual(lines[row["line"] - 1].strip(), row["source"])

    def test_deleted_variant_has_exactly_one_missing_call(self):
        expected = self.expectations()
        case = expected["deleted"]
        baseline = ROOT / "sources" / case["path"]
        variant = ROOT / "deleted" / case["path"]
        before = baseline.read_text(encoding="utf-8").splitlines()
        after = variant.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(before), len(after), "the variant preserves source locations")
        self.assertEqual(
            [i for i, pair in enumerate(zip(before, after), 1) if pair[0] != pair[1]],
            [case["line"]],
        )
        self.assertEqual(after[case["line"] - 1], "")
        self.assertEqual(
            [row["call"] for row in expected["calls"]
             if (row["path"], row["line"]) == (case["path"], case["line"])],
            [case["missing_call"]],
        )

    def test_sources_are_inert_fixture_data(self):
        self.assertTrue((ROOT / "sources").is_dir(), "the synthetic source tree is missing")
        for folder in ("sources", "deleted"):
            files = [file for file in (ROOT / folder).rglob("*") if file.is_file()]
            self.assertTrue(files, f"the {folder} source tree is empty")
            for file in files:
                with self.subTest(fixture=file.name):
                    raw = file.read_text(encoding="utf-8")
                    self.assertEqual(file.stat().st_mode & 0o111, 0)
                    self.assertFalse(raw.startswith("#!"))
                    hosts = set(re.findall(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.invalid", raw))
                    self.assertTrue(hosts)
                    self.assertLessEqual(hosts, {"example.invalid", "synthetic.example.invalid"})
                    self.assertNotRegex(raw, r"https?://(?!example\.invalid/)")


if __name__ == "__main__":
    unittest.main()
