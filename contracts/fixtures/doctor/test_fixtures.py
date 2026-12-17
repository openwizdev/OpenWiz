import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker

HERE = Path(__file__).resolve().parent


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def load(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"), object_pairs_hook=unique)


class Contract(unittest.TestCase):
    def test_report(self):
        # comment-ok: catches: a missing contract or one admitting the broken report alongside real rows.
        report = load("report.json")
        broken = load("broken.json")
        schema = HERE.parents[1] / f"{HERE.name}.v1.schema.json"
        self.assertTrue(schema.is_file(), f"No schema to reject {broken}")
        rules = load(schema)
        Draft202012Validator.check_schema(rules)
        validator = Draft202012Validator(rules, format_checker=FormatChecker())
        validator.validate(report)
        self.assertFalse(validator.is_valid(broken))
        checks = report["checks"]
        self.assertEqual({c["state"] for c in checks}, {"ok", "warn", "fail", "unknown"})
        for obj in (report, checks[1], checks[1]["fix"]):
            self.reject_extra(validator, report, obj)
        for key, bad in (("id", "other"), ("state", "pass"), ("detail", "SYNTHETIC_VALUE"),
                         ("fix", {"kind": "shell", "command": "example"})):
            self.assertFalse(validator.is_valid(dict(report, checks=[dict(checks[0], **{key: bad})])))
        for check in checks:
            if check["id"] not in ("state-dir", "state-files"):
                self.assertFalse(validator.is_valid(dict(report, checks=[dict(check, fix=checks[1]["fix"])])))

    def reject_extra(self, validator, report, obj):
        obj["extra"] = True
        self.assertFalse(validator.is_valid(report))
        del obj["extra"]

    def test_duplicate(self):
        # comment-ok: catches: last-key-wins parsing before schema validation can see a duplicate.
        with self.assertRaisesRegex(ValueError, "duplicate key"):
            load("duplicate.json")


if __name__ == "__main__":
    unittest.main()
