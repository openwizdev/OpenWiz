import argparse
from datetime import datetime
import json
from pathlib import Path
import re


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        assert key not in result, f"duplicate JSON key: {key}"
        result[key] = value
    return result


parser = argparse.ArgumentParser()
parser.add_argument("root", nargs="?", type=Path, default=Path("."))
fixture = parser.parse_args().root / "tests/fixtures/usage-routing"
case_file = fixture / "cases.json"
cases = json.loads(case_file.read_text(), object_pairs_hook=unique_keys) if case_file.exists() else []
assert cases, "no synthetic usage routing cases"
by_id = {case["id"]: case for case in cases}
assert len(by_id) == len(cases), "duplicate case ID"
guide = (fixture / "README.md").read_text()
rows = re.findall(r"^\| `([a-z-]+)` \| (B[56]) \|", guide, re.MULTILINE)
assert len(rows) == len(cases), "expected one guide row per case"
assert dict(rows) == {key: case["syntheticClaim"].removeprefix("syn-") for key, case in by_id.items()}, "guide claims differ"

for case in cases:
    order = case["syntheticRoleOrder"]
    assert len(order) == len(set(order)) > 0, case["id"]
    assert all(re.fullmatch(r"synthetic-[a-z]+", lane) for lane in order), case["id"]
    assert case["syntheticSteps"], case["id"]
    previous = None
    for step in case["syntheticSteps"]:
        now = datetime.strptime(step["syntheticAt"], "syn-%Y-%m-%dT%H:%M:%SZ")
        assert previous is None or now >= previous, case["id"]
        previous = now
        assert set(step.get("syntheticLanes", {})) <= set(order), case["id"]
        expected = step["syntheticExpect"]
        assert expected["syntheticLaunch"] is None or expected["syntheticLaunch"] in order, case["id"]
        assert type(expected["syntheticScrollCards"]) is int and expected["syntheticScrollCards"] in (0, 1), case["id"]
        assert expected["syntheticRunningJobChanged"] is False, case["id"]
print(f"{len(cases)} unique cases have valid decision rows and matching B5/B6 guide entries.")
