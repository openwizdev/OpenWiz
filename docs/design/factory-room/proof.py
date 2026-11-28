"""Check that the visual review has both targets and their text alternative."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent


class RoomTargets(unittest.TestCase):
    def test_review_bundle_has_both_viewports(self):
        for name in ("desktop", "phone"):
            self.assertTrue((ROOT / f"{name}.png").is_file(), f"{name} target missing")
        self.assertTrue((ROOT / "README.md").is_file(), "target descriptions missing")


if __name__ == "__main__":
    unittest.main()
