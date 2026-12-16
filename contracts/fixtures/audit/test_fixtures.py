#!/usr/bin/env python3
import copy
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import re
import sys
import unittest

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
CONTRACTS = HERE.parents[1]
CONTRACT = CONTRACTS / "audit.v1.md"
SCHEMA = CONTRACTS / "audit.v1.schema.json"
VALID = HERE / "valid"
SECTIONS = ("context_trimmed", "usage", "waste_avoided", "spend")


def pairs(items):
    seen = {}
    for key, value in items:
        if key in seen:
            raise ValueError("repeated key " + key)
        seen[key] = value
    return seen


def bad_constant(name):
    raise ValueError("non-finite number " + name)


def finite(text):
    number = float(text)
    if not math.isfinite(number):
        bad_constant(text)
    return number


def loads(text):
    return json.loads(text, object_pairs_hook=pairs, parse_constant=bad_constant, parse_float=finite)


def load(path):
    return loads(path.read_text(encoding="utf-8"))


def is_type(value, kind):
    return {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "boolean": type(value) is bool,
        "null": value is None,
        "integer": type(value) is int or (type(value) is float and value.is_integer()),
        "number": type(value) in (int, float) and math.isfinite(value),
    }[kind]


def is_num(value):
    return type(value) in (int, float)


def same(a, b):
    return a == b if is_num(a) and is_num(b) else a == b and type(a) is type(b)


def validate_2020_12_subset(value, schema, root, path="$"):
    if "$ref" in schema:
        return validate_2020_12_subset(value, root["$defs"][schema["$ref"].rsplit("/", 1)[-1]], root, path)
    if "oneOf" in schema:
        hits = sum(not validate_2020_12_subset(value, branch, root, path) for branch in schema["oneOf"])
        return [] if hits == 1 else [f"{path}: matches {hits} of oneOf"]
    if "not" in schema and not validate_2020_12_subset(value, schema["not"], root, path):
        return [f"{path}: matches not"]
    for branch in schema.get("allOf", []):
        if validate_2020_12_subset(value, branch, root, path):
            return [f"{path}: fails allOf"]
    kinds = schema.get("type")
    if kinds is not None:
        kinds = kinds if isinstance(kinds, list) else [kinds]
        if not any(is_type(value, kind) for kind in kinds):
            return [f"{path}: not {'/'.join(kinds)}"]
    errors = []
    if "const" in schema and not same(value, schema["const"]):
        errors.append(f"{path}: not {json.dumps(schema['const'])}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: not one of the enum")
    if isinstance(value, (int, float)) and type(value) is not bool:
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: above maximum")
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", len(value)):
            errors.append(f"{path}: wrong length")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: does not match pattern")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: too few items")
        for i, item in enumerate(value):
            errors += validate_2020_12_subset(item, schema.get("items", {}), root, f"{path}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        errors += [f"{path}: missing {key}" for key in schema.get("required", []) if key not in value]
        if schema.get("additionalProperties") is False:
            errors += [f"{path}: unexpected {key}" for key in value if key not in props]
        for key, sub in props.items():
            if key in value:
                errors += validate_2020_12_subset(value[key], sub, root, f"{path}.{key}")
    return errors


def utc(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def banned_in(text, phrases):
    low = text.lower()
    return [p for p in phrases if re.search(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])", low)]


def rules_beyond_schema(doc, phrases):
    errors = []
    measured_at = utc(doc["measured_at"])
    s = doc["sections"]
    ctx = s["context_trimmed"]
    if ctx["state"] == "measured":
        if any(a["after"] > a["before"] for a in ctx["applied"]):
            errors.append("context_trimmed: an after above its before is not a trim")
        if ctx["value"] != sum(a["before"] - a["after"] for a in ctx["applied"]):
            errors.append("context_trimmed: value is not the sum of before minus after")
        if any(utc(a["applied_at"]) > measured_at for a in ctx["applied"]):
            errors.append("context_trimmed: applied after measured_at")
    use = s["usage"]
    if use["state"] == "measured":
        w = use["window"]
        if utc(w["to"]) != measured_at or utc(w["from"]) != measured_at - timedelta(days=14):
            errors.append("usage: window is not the 14 days ending at measured_at")
        if use["value"] != sum(lane["readings"] for lane in use["lanes"]):
            errors.append("usage: value is not the number of readings")
        ids = [lane["lane"] for lane in use["lanes"]]
        if len(set(ids)) != len(ids):
            errors.append("usage: a lane is listed twice")
        for lane in use["lanes"]:
            labels = [win["label"] for win in lane["windows"]]
            if len(set(labels)) != len(labels):
                errors.append("usage: a window label is listed twice in a lane")
            if max(win["readings"] for win in lane["windows"]) > lane["readings"]:
                errors.append("usage: a window counts more readings than its lane")
            if lane["readings"] > sum(win["readings"] for win in lane["windows"]):
                errors.append("usage: a lane counts a reading with no window")
            for win in lane["windows"]:
                if win["latest_used_percent"] > win["max_used_percent"]:
                    errors.append("usage: latest reading above the highest")
                if not utc(w["from"]) <= utc(win["last_checked_at"]) <= utc(w["to"]):
                    errors.append("usage: a reading outside the window")
    waste = s["waste_avoided"]
    if waste["state"] == "measured" and waste["value"] != sum(waste["counts"].values()):
        errors.append("waste_avoided: value is not the sum of the counts")
    spend = s["spend"]
    if spend["state"] == "measured":
        metered = [t for t in spend["tickets"] if t["state"] == "metered"]
        if spend["metered_count"] != len(metered):
            errors.append("spend: metered_count does not match the tickets")
        if spend["unmetered_count"] != len(spend["tickets"]) - len(metered):
            errors.append("spend: unmetered_count does not match the tickets")
        if not math.isclose(spend["value"], sum(t["credits"] for t in metered), rel_tol=0, abs_tol=1e-6):
            errors.append("spend: value is not the sum of metered credits")
        keys = [(t["repository"].lower(), t["ticket"]) for t in spend["tickets"]]
        if len(set(keys)) != len(keys):
            errors.append("spend: a ticket is listed twice")
    for text in strings(doc):
        for phrase in banned_in(text, phrases):
            errors.append(f"comparison wording: {phrase}")
    return errors


def pin():
    blocks = re.findall(r"^```audit-v1\n(.*?)^```", CONTRACT.read_text(encoding="utf-8"), re.M | re.S)
    if len(blocks) != 1:
        raise AssertionError(f"expected one audit-v1 pin block, found {len(blocks)}")
    return loads(blocks[0])


def at(node, *keys):
    for key in keys:
        node = node.get(key, {}) if isinstance(node, dict) else {}
    return node


def check(doc, schema, phrases):
    errors = validate_2020_12_subset(doc, schema, schema)
    return errors or rules_beyond_schema(doc, phrases)


def drop(*path):
    def edit(doc):
        node = doc
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]
    return edit


def put(value, *path):
    def edit(doc):
        node = doc
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
    return edit


SEC = ("sections",)
INVALID_BY_CATCH = {
    "a measured number accepted without its method.": [
        ("number without method", drop(*SEC, "context_trimmed", "method"), "context_trimmed: matches 0 of oneOf"),
        ("usage without method", drop(*SEC, "usage", "method"), "usage: matches 0 of oneOf"),
        ("waste without method", drop(*SEC, "waste_avoided", "method"), "waste_avoided: matches 0 of oneOf"),
        ("spend without method", drop(*SEC, "spend", "method"), "spend: matches 0 of oneOf"),
    ],
    "a measured number accepted without its source.": [
        ("number without source", drop(*SEC, "context_trimmed", "source"), "context_trimmed: matches 0 of oneOf"),
        ("usage without source", drop(*SEC, "usage", "source"), "usage: matches 0 of oneOf"),
        ("waste without source", drop(*SEC, "waste_avoided", "source"), "waste_avoided: matches 0 of oneOf"),
        ("spend without source", drop(*SEC, "spend", "source"), "spend: matches 0 of oneOf"),
    ],
    "a section labelled with another section's method or source.": [
        ("wrong method", put("usage-history-14d", *SEC, "context_trimmed", "method"), "context_trimmed: matches 0"),
        ("wrong source", put("usage-history", *SEC, "spend", "source"), "spend: matches 0 of oneOf"),
        ("empty method", put("", *SEC, "waste_avoided", "method"), "waste_avoided: matches 0 of oneOf"),
    ],
    "the context figure shown without its estimate label.": [
        ("context without label", drop(*SEC, "context_trimmed", "label"), "context_trimmed: matches 0 of oneOf"),
        ("measured without unit", drop(*SEC, "spend", "unit"), "spend: matches 0 of oneOf"),
    ],
    "unknown accepted with no reason, an empty one, or one outside the list.": [
        ("unknown without reason", put({"state": "unknown"}, *SEC, "usage"), "usage: matches 0 of oneOf"),
        ("unknown empty reason", put({"state": "unknown", "reason": ""}, *SEC, "usage"), "usage: matches 0"),
        ("unknown null reason", put({"state": "unknown", "reason": None}, *SEC, "spend"), "spend: matches 0"),
        ("reason for another section", put({"state": "unknown", "reason": "unmetered"}, *SEC, "usage"),
         "usage: matches 0 of oneOf"),
    ],
    "unknown shown as 0 (an unknown section carrying a value).": [
        ("unknown with zero", put({"state": "unknown", "reason": "no-records", "value": 0}, *SEC, "spend"),
         "spend: matches 0 of oneOf"),
        ("measured null value", put(None, *SEC, "waste_avoided", "value"), "waste_avoided: matches 0 of oneOf"),
    ],
    "a measured section with no rows behind its number.": [
        ("context no rows", put([], *SEC, "context_trimmed", "applied"), "context_trimmed: matches 0 of oneOf"),
        ("usage no lanes", put([], *SEC, "usage", "lanes"), "usage: matches 0 of oneOf"),
        ("waste no receipts", put(0, *SEC, "waste_avoided", "receipts"), "waste_avoided: matches 0 of oneOf"),
        ("usage reading after window", put("2026-12-15T12:00:01Z", *SEC, "usage", "lanes", 0, "windows", 0, "last_checked_at"),
         "usage: a reading outside the window"),
        ("context applied after measured", put("2026-12-15T12:00:01Z", *SEC, "context_trimmed", "applied", 0, "applied_at"),
         "context_trimmed: applied after measured_at"),
    ],
    "a missing or extra section, or a fifth claim slipped in.": [
        ("missing section", drop(*SEC, "spend"), "$.sections: missing spend"),
        ("extra section", put({"state": "unknown", "reason": "no-records"}, *SEC, "saved"), "unexpected saved"),
    ],
    "a report that says it was sent, or drops the footer's exact words.": [
        ("sent true", put(True, "sent"), "$.sent: not false"),
        ("footer changed", put("Measured on this machine.", "footer"), "$.footer: not"),
        ("other scope", put("fleet", "scope"), "$.scope: not"),
    ],
    "unmetered spend stored as zero credits.": [
        ("unmetered as zero", put(0, *SEC, "spend", "tickets", 2, "credits"), "spend: matches 0 of oneOf"),
        ("all unmetered measured", lambda d: d["sections"]["spend"].update(
            value=0, metered_count=0, unmetered_count=1, tickets=[d["sections"]["spend"]["tickets"][2]]),
         "spend: matches 0 of oneOf"),
    ],
    "totals that disagree with the rows they are made of.": [
        ("context sum", put(9999, *SEC, "context_trimmed", "value"), "context_trimmed: value is not the sum"),
        ("after above before", put(9500, *SEC, "context_trimmed", "applied", 0, "after"), "not a trim"),
        ("usage count", put(10, *SEC, "usage", "value"), "usage: value is not the number of readings"),
        ("usage 7 days", put("2026-12-08T12:00:00Z", *SEC, "usage", "window", "from"), "not the 14 days"),
        ("usage days 7", put(7, *SEC, "usage", "window", "days"), "usage: matches 0 of oneOf"),
        ("usage latest above max", put(90, *SEC, "usage", "lanes", 0, "windows", 0, "latest_used_percent"), "latest reading"),
        ("usage over 100", put(101, *SEC, "usage", "lanes", 0, "windows", 0, "max_used_percent"), "usage: matches 0 of oneOf"),
        ("usage window above lane", put(7, *SEC, "usage", "lanes", 0, "windows", 0, "readings"),
         "usage: a window counts more readings than its lane"),
        ("usage lane above windows", lambda d: (put(11, *SEC, "usage", "lanes", 0, "readings")(d), put(14, *SEC, "usage", "value")(d)),
         "usage: a lane counts a reading with no window"),
        ("usage duplicate window", put("5h", *SEC, "usage", "lanes", 0, "windows", 1, "label"),
         "usage: a window label is listed twice in a lane"),
        ("usage duplicate lane", put("local:claude:demo", *SEC, "usage", "lanes", 1, "lane"),
         "usage: a lane is listed twice"),
        ("one reading counted per window", lambda d: d["sections"]["usage"].update(value=2, lanes=[ONE_READING_TWO_WINDOWS]),
         "usage: value is not the number of readings"),
        ("waste sum", put(5, *SEC, "waste_avoided", "value"), "waste_avoided: value is not the sum"),
        ("waste negative", put(-1, *SEC, "waste_avoided", "counts", "left_running"), "waste_avoided: matches 0"),
        ("spend sum", put(1000, *SEC, "spend", "value"), "spend: value is not the sum of metered credits"),
        ("spend count", put(3, *SEC, "spend", "metered_count"), "spend: metered_count does not match"),
        ("spend unmetered count", put(0, *SEC, "spend", "unmetered_count"), "spend: unmetered_count does not"),
        ("spend duplicate ticket", put(11, *SEC, "spend", "tickets", 1, "ticket"), "spend: a ticket is listed twice"),
    ],
    "comparison wording carried into the report through any text field.": [
        ("comparison in window label", put("vs single agent", *SEC, "usage", "lanes", 0, "windows", 0, "label"),
         "comparison wording"),
    ],
    "a private value (email, account id, free text) accepted in a report field.": [
        ("email as unmetered reason", put("ask a@example.com", *SEC, "spend", "tickets", 2, "reason"), "spend: matches 0"),
        ("free text unmetered reason", put("no cost record", *SEC, "spend", "tickets", 2, "reason"), "spend: matches 0"),
        ("account id in lane", put("local:claude:acct_syn12", *SEC, "usage", "lanes", 0, "lane"), "usage: matches 0"),
        ("email in window label", put("a@example.com", *SEC, "usage", "lanes", 0, "windows", 0, "label"), "usage: matches 0"),
        ("token in window label", put("sk-" + "A" * 20, *SEC, "usage", "lanes", 0, "windows", 0, "label"), "usage: matches 0"),
    ],
}
ONE_READING_TWO_WINDOWS = {"lane": "local:claude:demo", "readings": 1, "windows": [
    {"label": "5h", "readings": 1, "latest_used_percent": 9, "max_used_percent": 9, "last_checked_at": "2026-12-15T11:00:00Z"},
    {"label": "weekly", "readings": 1, "latest_used_percent": 30, "max_used_percent": 30, "last_checked_at": "2026-12-15T11:00:00Z"}]}
VALID_EDGES = [
    ("one reading with two windows counts once", lambda d: d["sections"]["usage"].update(value=1, lanes=[ONE_READING_TWO_WINDOWS])),
    ("window days as 14.0", put(14.0, *SEC, "usage", "window", "days")),
    ("percent at 100", put(100, *SEC, "usage", "lanes", 0, "windows", 0, "max_used_percent")),
    ("reading at window start", put("2026-12-01T12:00:00Z", *SEC, "usage", "lanes", 0, "windows", 0, "last_checked_at")),
    ("reading at window end", put("2026-12-15T12:00:00Z", *SEC, "usage", "lanes", 0, "windows", 0, "last_checked_at")),
    ("applied at measured_at", put("2026-12-15T12:00:00Z", *SEC, "context_trimmed", "applied", 0, "applied_at")),
    ("measured zero events", lambda d: d["sections"]["waste_avoided"].update(
        value=0, counts=dict.fromkeys(d["sections"]["waste_avoided"]["counts"], 0))),
    ("zero trim", lambda d: d["sections"]["context_trimmed"].update(
        value=0, applied=[dict(d["sections"]["context_trimmed"]["applied"][0], after=9000)])),
    ("metered zero credits", lambda d: d["sections"]["spend"].update(
        value=0, metered_count=1, unmetered_count=0, tickets=[dict(d["sections"]["spend"]["tickets"][0], credits=0)])),
]
INVALID = [case for cases in INVALID_BY_CATCH.values() for case in cases]


CATCHES = {
    "test_valid_fixtures_pass": "a schema so strict the contract's own examples fail, or a fixture that drifted from it.",
    "test_boundary_values_pass": "an edge value the contract allows (100 percent, a measured 0, a window edge) refused.",
    "test_fixtures_cover_every_section_both_ways": 'a "complete" fixture with an unknown section, or an "all unknown" one with a number.',
    "test_invalid_documents_fail": "a forbidden document accepted; each case's own catch is its INVALID_BY_CATCH key.",
    "test_parser_refusals": 'a repeated key silently replaced, or NaN or an overflowing 1e400 read as a number.',
    "test_contract_pin_matches_schema": 'the prose pin and the schema naming different units, methods, sources, reasons or footer.',
    "test_contract_has_no_comparison_claim": 'comparison wording against another product or a single agent in the contract prose.',
    "test_planted_comparison_is_caught": 'a scan that passes clean text but misses a real comparison claim.',
    "test_agrees_with_a_reference_validator": 'the in-file validator accepting what JSON Schema 2020-12 refuses, or the reverse.',
}


class AuditFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = load(SCHEMA)
        cls.pin = pin()
        cls.phrases = cls.pin["banned_phrases"]
        cls.complete = load(VALID / "complete.json")

    def test_every_test_names_its_catch(self):
        names = sorted(n for n in dir(self) if n.startswith("test_") and n != "test_every_test_names_its_catch")
        self.assertEqual(names, sorted(CATCHES))
        self.assertTrue(all(INVALID_BY_CATCH.values()))

    def test_valid_fixtures_pass(self):
        names = sorted(p.name for p in VALID.glob("*.json"))
        self.assertEqual(names, ["all-unknown.json", "complete.json"])
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(check(load(VALID / name), self.schema, self.phrases), [])

    def test_boundary_values_pass(self):
        for name, edit in VALID_EDGES:
            with self.subTest(name=name):
                doc = copy.deepcopy(self.complete)
                edit(doc)
                self.assertEqual(check(doc, self.schema, self.phrases), [])

    def test_fixtures_cover_every_section_both_ways(self):
        unknown = load(VALID / "all-unknown.json")
        self.assertEqual([self.complete["sections"][s]["state"] for s in SECTIONS], ["measured"] * 4)
        self.assertEqual([unknown["sections"][s]["state"] for s in SECTIONS], ["unknown"] * 4)
        self.assertEqual(list(self.complete["sections"]), list(SECTIONS))
        for name, sec in unknown["sections"].items():
            self.assertEqual(sorted(sec), ["reason", "state"], name)

    def test_invalid_documents_fail(self):
        for catch, cases in INVALID_BY_CATCH.items():
            for name, edit, expected in cases:
                with self.subTest(name=name, catches=catch):
                    doc = copy.deepcopy(self.complete)
                    edit(doc)
                    errors = check(doc, self.schema, self.phrases)
                    self.assertNotEqual(errors, [], f"{name} was accepted")
                    self.assertIn(expected, errors[0], f"{name}: {errors}")

    def test_parser_refusals(self):
        text = (VALID / "all-unknown.json").read_text(encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "repeated key sent"):
            loads(text.replace('"sent": false,', '"sent": false, "sent": false,'))
        with self.assertRaisesRegex(ValueError, "non-finite number NaN"):
            loads(json.dumps(self.complete).replace('"value": 9,', '"value": NaN,'))
        with self.assertRaisesRegex(ValueError, "non-finite number Infinity"):
            loads(json.dumps(self.complete).replace('"value": 9,', '"value": Infinity,'))
        with self.assertRaisesRegex(ValueError, "non-finite number 1e400"):
            loads(json.dumps(self.complete).replace('"value": 1234.5,', '"value": 1e400,'))

    def test_contract_pin_matches_schema(self):
        p, defs = self.pin, self.schema.get("$defs", {})
        report = at(defs, "report", "properties")
        self.assertEqual(p["schema"], at(report, "schema", "const"))
        self.assertEqual(p["footer"], "Measured on this machine. Nothing was sent.")
        self.assertEqual(p["footer"], at(report, "footer", "const"))
        self.assertEqual(p["scope"], at(report, "scope", "const"))
        self.assertIs(p["sent"], at(report, "sent", "const"))
        self.assertEqual(list(p["sections"]), list(SECTIONS))
        self.assertEqual(list(at(defs, "sections", "properties")), list(SECTIONS))
        for name in SECTIONS:
            for field, value in p["sections"][name]["labels"].items():
                self.assertEqual(at(defs, name + "_measured", "properties", field, "const"), value, f"{name}.{field}")
            reasons = at(defs, name + "_unknown", "properties", "reason", "enum")
            self.assertEqual(reasons, p["sections"][name]["unknown_reasons"], name)
        self.assertEqual(p["sections"]["context_trimmed"]["labels"]["method"], "utf8-bytes-div-4-ceil")
        self.assertEqual(p["sections"]["context_trimmed"]["labels"]["label"], "estimate")
        self.assertIn("no-before-state", p["sections"]["context_trimmed"]["unknown_reasons"])
        self.assertIn("unmetered", p["sections"]["spend"]["unknown_reasons"])
        unmetered = at(defs, "unmetered_reason", "enum")
        self.assertEqual(unmetered, p["sections"]["spend"]["unmetered_reasons"])

    def test_contract_has_no_comparison_claim(self):
        prose = re.sub(r"^```audit-v1\n.*?^```", "", CONTRACT.read_text(encoding="utf-8"), flags=re.M | re.S)
        self.assertEqual(banned_in(prose, self.phrases), [])
        for phrase in ("saved vs", "vs a single agent", "versus", "compared to", "baseline", "single agent"):
            self.assertTrue(banned_in(phrase, self.phrases), phrase)

    def test_planted_comparison_is_caught(self):
        planted = "Audit: 3x cheaper vs a single agent, compared to Codex."
        self.assertEqual(banned_in(planted, self.phrases), ["vs", "compared to", "single agent"])
        self.assertEqual(banned_in("Waste avoided: 4 events.", self.phrases), [])

    def test_agrees_with_a_reference_validator(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema is not installed; the in-file validator stands alone")
        jsonschema.Draft202012Validator.check_schema(self.schema)
        ref = jsonschema.Draft202012Validator(self.schema)
        docs = [load(p) for p in sorted(VALID.glob("*.json"))]
        for _, edit in VALID_EDGES:
            doc = copy.deepcopy(self.complete)
            edit(doc)
            docs.append(doc)
        for _, edit, _ in INVALID:
            doc = copy.deepcopy(self.complete)
            edit(doc)
            docs.append(doc)
        for doc in docs:
            self.assertEqual(ref.is_valid(doc), not validate_2020_12_subset(doc, self.schema, self.schema), json.dumps(doc)[:200])


if __name__ == "__main__":
    unittest.main()
