import json
from pathlib import Path
import re
import shlex
import sys


def check_settings(example, expected):
    args = shlex.split(example.replace("<driver>", "synthetic-driver"))
    assert args[:4] == ["openwiz", "settings", "set", "drivers.synthetic-driver"], (
        "expected a settings write for the selected driver"
    )
    failures = []
    if args[5:] != ["--by", "Wiz chat"]:
        failures.append("expected --by with Wiz chat as one argument")
    try:
        value = json.loads(args[4])
    except (IndexError, json.JSONDecodeError):
        value = None
    if value is not expected:
        failures.append(f"expected the JSON boolean {json.dumps(expected)}")
    assert not failures, ", ".join(failures)


def check_cleanup(page):
    records = [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", page, re.S)]
    assert len(records) == 2, "expected populated and empty cleanup examples"
    for record in records:
        assert isinstance(record, dict) and set(record) == {"runs", "machines"}, (
            "expected an object with both resource arrays"
        )
        for ids in record.values():
            assert isinstance(ids, list) and all(
                isinstance(item, str) and item for item in ids
            ), "expected arrays of nonempty IDs"
    assert all(records[0].values()), "the populated example must exercise both resource types"
    assert not any(records[1].values()), "the empty example must require no cleanup"


def check_kit(page):
    blocks = re.findall(r"```text\n(.*?)\n```", page, re.S)
    lines = [block.splitlines() for block in blocks]
    assert all(": " in line and line.split(": ", 1)[1] for kit in lines for line in kit), (
        "expected a result message on each kit line"
    )
    checks = [[line.split(": ", 1)[0] for line in kit] for kit in lines]
    complete = ["pass version", "pass start", "pass wake", "pass stop", "pass token"]
    assert checks == [complete, complete[:-1]], "expected a complete kit and a kit missing token"


def check_steps(page):
    assert re.findall(r"^\d+\. `(\w+\.py)`", page, re.M) == [
        "fetch.py", "key.py", "live_check.py",
    ], "expected fetch, key and live check in order"
    assert "`<driver> <work-folder>`" in page, "expected both positional arguments"
    assert re.findall(r"^\| `(\d+)` \|", page, re.M) == ["0", "1", "2"], (
        "expected separate success, refusal and error exits"
    )


def main():
    path = Path(sys.argv[1]) if len(sys.argv) == 2 else Path("docs/drivers/install-steps.md")
    page = path.read_text(encoding="utf-8")
    commands = re.findall(r"`(openwiz settings set [^`]+)`", page)
    assert len(commands) == 2, "expected both the enable command and the turn-off instruction"

    checks = [
        ("enable command", check_settings, (commands[0], True)),
        ("turn-off instruction", check_settings, (commands[1], False)),
        ("cleanup examples", check_cleanup, (page,)),
        ("kit examples", check_kit, (page,)),
        ("step arguments, order and exits", check_steps, (page,)),
    ]
    failed = False
    for name, check, args in checks:
        try:
            check(*args)
        except AssertionError as error:
            print(f"FAIL {name}: {error}")
            failed = True
        else:
            print(f"PASS {name}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
