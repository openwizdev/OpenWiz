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
        validator.validate(load("empty.json"))
        row = report["specs"][0]
        counts = row["tickets"]
        self.assertEqual(counts["total"], "unknown")
        self.assertEqual(counts["merged"], 0)
        for obj in (report, report["read"], report["page"], row, counts):
            self.reject_extra(validator, report, obj)
        fields = [(counts, k) for k in counts] + [(row, "agents_running"), (report["page"], "total")]
        complete = dict(report, read={"state": "complete"})
        for obj, key in fields:
            obj[key] = 0
        self.assertTrue(validator.is_valid(complete))
        for obj, key in fields:
            obj[key] = "unknown"
            self.assertFalse(validator.is_valid(complete))
            for value in ("unknown", 0, False, -1, "0", None):
                obj[key] = value
                self.assertEqual(validator.is_valid(report), type(value) is int and value == 0 or value == "unknown")
            obj[key] = 0
        for limit in (0, 101):
            self.assertFalse(validator.is_valid(dict(report, page=dict(report["page"], limit=limit))))
        row["title_len_capped"] = "x" * 120
        self.assertTrue(validator.is_valid(report))
        row["title_len_capped"] += "x"
        self.assertFalse(validator.is_valid(report))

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
