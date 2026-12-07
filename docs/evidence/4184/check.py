import copy
import json
from pathlib import Path

STEPS = ["fetch", "key", "live_check"]
CHECKS = ["version", "start", "wake", "stop", "token"]


def check(case):
    inputs, expected = case["inputs"], case["expected"]
    order = []
    failure = None
    for name in STEPS:
        outcome = inputs["steps"][name]
        if outcome == "missing":
            failure = f"missing_{name}"
            break
        order.append(name)
        if outcome != "pass":
            failure = outcome
            break
    assert expected["step_order"] == order, "stopped step order"
    if failure is None:
        kit = inputs["kit"]
        if "fail" in kit.values():
            failure = "kit_failed"
        elif list(kit) != CHECKS or any(value != "pass" for value in kit.values()):
            failure = "kit_incomplete"
    assert expected["turn_on_attempted"] == (failure is None), "five checks before turn-on"
    if failure is None and inputs["settings"] == "write_failed":
        failure = "settings_write_failed"
    resources = inputs["started"]
    cleanup = resources["runs"] + resources["machines"] if failure else []
    assert expected["runner_cleanup_order"] == cleanup, "all recorded resources stopped on failure"
    assert expected["result"] == (failure or "installed"), "owner result"
    assert expected["owner_reply"], "owner reply is present"


def rejects(case, field, value, reason):
    broken = copy.deepcopy(case)
    broken["expected"][field] = value
    try:
        check(broken)
    except AssertionError as error:
        if str(error) == reason:
            return
        raise
    raise AssertionError(f"accepted broken trace: {reason}")


def main():
    root = Path(__file__).resolve().parents[3]
    cases = json.loads((root / "tests/driver-cases/3474/install-cases.json").read_text())
    for case in cases:
        check(case)
    by_result = {case["expected"]["result"]: case for case in cases}
    assert len(cases) == len(by_result) == 7
    rejects(by_result["fetch_refused"], "step_order", ["fetch", "key"], "stopped step order")
    rejects(by_result["kit_incomplete"], "turn_on_attempted", True, "five checks before turn-on")
    failure = by_result["settings_write_failed"]
    cleanup = failure["expected"]["runner_cleanup_order"]
    assert len(cleanup) >= 2
    rejects(failure, "runner_cleanup_order", cleanup[:-1], "all recorded resources stopped on failure")
    print("7 synthetic cases passed; 3 broken traces refused")


if __name__ == "__main__":
    main()
