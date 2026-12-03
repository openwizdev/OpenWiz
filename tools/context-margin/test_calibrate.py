import datetime
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import calibrate


class CalibrationTest(unittest.TestCase):
    def test_measures_outward_bounds_relative_to_the_utf8_estimate(self):
        samples = ("ééé", "one two abc")
        counts = {"ééé": 3, "one two abc": 2}
        measured = calibrate.measure(samples, {"gpt": ("synthetic counter", counts.__getitem__)},
                                     datetime.date(2026, 11, 30))
        self.assertEqual(measured, {
            "schema": "openwiz.context-window-margin.v1",
            "families": {
                "claude": {"status": "unmeasured"},
                "gpt": {"status": "measured", "counter": "synthetic counter",
                        "measured_on": "2026-11-30", "low_percent": -34, "high_percent": 50},
            },
        })

    def test_incomplete_counter_does_not_write_and_retry_preserves_other_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "margin.json"
            previous = (calibrate.MARGIN_FILE.parent / "fixtures/context-window/answers/margin.json").read_bytes()
            path.write_bytes(previous)
            other = root / "elsewhere.txt"
            other.write_text("untouched", encoding="utf-8")
            with (patch.dict(os.environ, {"ANTHROPIC_API_KEY": "synthetic-test-key"}),
                patch.object(calibrate, "MARGIN_FILE", path),
                patch.object(calibrate, "public_samples", return_value=("first sample", "second sample")),
                patch.object(calibrate, "gpt_counter", return_value=("synthetic counter", lambda _: 3)),
                patch.object(calibrate, "count_claude", side_effect=[4, None]),
            ):
                with self.assertRaisesRegex(ValueError, "positive integer"):
                    calibrate.run(gpt_only=False, write=True)
                self.assertEqual(path.read_bytes(), previous)
                with patch.object(calibrate, "count_claude", return_value=4):
                    with patch.object(calibrate.os, "replace", side_effect=OSError):
                        with self.assertRaises(OSError):
                            calibrate.run(gpt_only=False, write=True)
                    self.assertEqual(path.read_bytes(), previous)
                    result = calibrate.run(gpt_only=False, write=True)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), result)
                self.assertEqual(result["families"]["claude"]["status"], "measured")
                self.assertEqual(other.read_text(encoding="utf-8"), "untouched")
                self.assertEqual(sorted(p.name for p in root.iterdir()), ["elsewhere.txt", "margin.json"])

    def test_unreadable_existing_file_stops_before_any_counters_run(self):
        with (patch.dict(os.environ, {"ANTHROPIC_API_KEY": "synthetic-test-key"}),
              patch.object(Path, "read_bytes", side_effect=PermissionError),
              patch.object(calibrate, "public_samples") as samples):
            with self.assertRaises(PermissionError):
                calibrate.run(gpt_only=False, write=True)
            samples.assert_not_called()

    def test_missing_key_fails_before_reading_or_writing(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(calibrate, "public_samples") as samples:
            with self.assertRaisesRegex(ValueError, "ANTHROPIC_API_KEY"):
                calibrate.run(gpt_only=False, write=True)
            samples.assert_not_called()


if __name__ == "__main__":
    unittest.main()
