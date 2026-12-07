#!/usr/bin/env python3
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / "contracts" / "fixtures" / "persona"


class CheckPersonas(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pack = self.root / "syn-quill-relay"
        self.pack.mkdir()
        for name in ("persona.json", "theme.json"):
            shutil.copyfile(FIXTURES / name, self.pack / name)

    def run_checker(self):
        result = subprocess.run([sys.executable, "-I", str(HERE / "check_personas.py"), str(self.root)],
                                capture_output=True, text=True, check=False)
        return result.returncode, result.stdout, result.stderr

    def test_missing_theme_refuses_and_retry_keeps_existing_data(self):
        persona, theme = (self.pack / name for name in ("persona.json", "theme.json"))
        before = (persona.read_bytes(), theme.read_bytes())
        saved = self.root / "saved-theme.json"
        theme.rename(saved)
        code, _, err = self.run_checker()
        self.assertEqual(code, 1, "a missing theme must be refused")
        self.assertIn("theme.json", err)
        self.assertEqual(list(self.pack.iterdir()), [persona])
        self.assertEqual((persona.read_bytes(), saved.read_bytes()), before)
        saved.rename(theme)
        self.assertEqual(self.run_checker()[0], 0)
        self.assertEqual((persona.read_bytes(), theme.read_bytes()), before)

    def test_refuses_role_mismatch_and_unexpected_fields(self):
        theme = self.pack / "theme.json"
        valid_theme = theme.read_bytes()
        theme.write_bytes((self.pack / "persona.json").read_bytes())
        self.assertEqual(self.run_checker()[0], 1, "a persona file cannot be a theme")

        changed = json.loads(valid_theme)
        changed["sounds"]["enabled"] = True
        theme.write_text(json.dumps(changed), encoding="utf-8")
        self.assertEqual(self.run_checker()[0], 1, "a theme cannot enable its own sounds")

    def test_refuses_mismatched_pack_id(self):
        theme = self.pack / "theme.json"
        changed = json.loads(theme.read_bytes())
        changed["id"] = "some-other-pack"
        theme.write_text(json.dumps(changed), encoding="utf-8")
        self.assertEqual(self.run_checker()[0], 1, "the theme ID must match its pack directory")


if __name__ == "__main__":
    unittest.main()
