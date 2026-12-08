from pathlib import Path
import unittest


class Checklist(unittest.TestCase):
    def test_each_live_check_has_a_pass_rule_and_blank_observation(self):
        path = Path(__file__).resolve().parents[2] / "home-live-check.md"
        self.assertTrue(path.is_file(), "the owner has no evidence checklist")
        rows = [line.split("|")[1:-1] for line in path.read_text().splitlines()
                if line.startswith("| ") and line.endswith(" |")]
        expected = [
            "Commit", "Standing loops", "Boot and settings", "Elapsed Mac-off window",
            "Phone access", "Fresh ok lines", "Quiet chat", "Publisher", "Settings backup",
            "Watchdog recovery", "Update before yes", "Update after yes", "Issue tracker",
        ]
        self.assertEqual([row[0].strip() for row in rows[2:]], expected)
        for name, rule, observation in rows[2:]:
            with self.subTest(check=name.strip()):
                self.assertTrue(rule.strip())
                self.assertEqual(observation.strip(), "")


if __name__ == "__main__":
    unittest.main()
