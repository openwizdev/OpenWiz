import argparse
import json
import re
from pathlib import Path


def require(condition, message):
    if not condition:
        raise SystemExit(f"FAIL V1: {message}")


parser = argparse.ArgumentParser()
parser.add_argument("--comment", type=Path, help="saved REST response for one issue comment")
args = parser.parse_args()
record = Path("docs/drivers/api-checks/modal.md")
require(record.is_file(), "Modal API-check record is absent")
body = record.read_text(encoding="utf-8")
lines = body.splitlines()
require(len(lines) == 8 and lines[0] == "openwiz:api-check v1", "invalid record form")
require(re.fullmatch(r"result: (pass|later: .+)", lines[1]), "invalid disposition")
for name, line in zip(("start", "wake", "stop", "running", "cost", "login"), lines[2:]):
    require(line.startswith(f"{name}: "), f"missing or misordered {name} finding")
    require(re.search(r"https://modal\.com/\S+ \(read \d{4}-\d{2}-\d{2}\)", line),
            f"missing dated Modal source for {name}")
print("PASS V1: six findings with dated Modal sources and a disposition")
if args.comment:
    comment = json.loads(args.comment.read_text(encoding="utf-8"))
    require(comment.get("issue_url") == "https://api.github.com/repos/openwizdev/OpenWiz/issues/3482",
            "comment is on the wrong issue")
    require(comment.get("body", "").removesuffix("\n") == body.removesuffix("\n"),
            "driver-ticket comment differs from the record")
    print("PASS V1: issue #3482 comment matches the record")
