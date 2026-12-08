import re
import unittest
from pathlib import Path

MATRIX = Path(__file__).resolve().parents[2] / "testing" / "factory-room-acceptance.md"

REQUIRED = {
    "WizBar": ("I3", "#3898"),
    "T3 Code desktop": ("I3", "#3898", "I8", "#3921"),
    "T3 Connect phone": ("I4", "#4123", "#3898"),
    "WebGL loss": ("I3", "#3890"),
    "Sustained low frame rate": ("I4", "#4123", "#3890"),
    "Reduced motion": ("I3", "#3890"),
    "Keyboard traversal": ("I7", "#3914", "#4119"),
    "Missing owner source": ("I3", "#3891", "#4119"),
    "Inspect": ("I3", "#3893"),
    "Prioritize": ("I5", "#3896"),
    "Public four counters": ("I6", "#3900"),
    "Public unavailable": ("I6", "#3900"),
    "Public data boundary": ("I6", "#3900"),
    "Public controls": ("I6", "#3900"),
}


class AcceptanceMatrix(unittest.TestCase):
    def test_required_scenarios_have_setup_observation_and_proof_owner(self):
        document = MATRIX.read_text(encoding="utf-8") if MATRIX.is_file() else ""
        rows = [
            [cell.strip() for cell in line.strip("|").split("|")]
            for line in document.splitlines()
            if line.startswith("| ") and not line.startswith("| Case |")
        ]
        names = [row[0] for row in rows]
        self.assertEqual(set(REQUIRED) - set(names), set(), "required room cases are missing")
        for row in rows:
            name = row[0]
            if name not in REQUIRED:
                continue
            with self.subTest(case=name):
                self.assertEqual(names.count(name), 1)
                self.assertEqual(len(row), 5, "each case needs setup, exercise, observation and proof")
                self.assertTrue(all(row[1:4]), "setup, exercise and observation must be present")
                cited = set(re.findall(r"I[1-8]|#[0-9]+", row[4]))
                self.assertTrue(set(REQUIRED[name]) <= cited, "missing claim or runtime-proof ticket")


if __name__ == "__main__":
    unittest.main()
