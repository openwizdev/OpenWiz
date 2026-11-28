import re
import sys
from pathlib import Path

record_path = Path("docs/drivers/api-checks/e2b.md")
if not record_path.is_file():
    sys.exit("V1: E2B API-check record is absent")

record = record_path.read_text(encoding="utf-8")
lines = record.splitlines()
if len(lines) != 8 or lines[0] != "openwiz:api-check v1":
    sys.exit("V1: expected the API-check marker and eight record lines")
if not re.fullmatch(r"result: (?:pass|later: \S.*)", lines[1]):
    sys.exit("V1: disposition must be pass or later with a reason")
for field, line in zip(("start", "wake", "stop", "running", "cost", "login"), lines[2:]):
    if not re.fullmatch(rf"{field}: .+ — https://(?:docs\.)?e2b\.dev/\S+ \(read \d{{4}}-\d{{2}}-\d{{2}}\)", line):
        sys.exit(f"V1: {field} needs a finding, vendor source and read date")

if len(sys.argv) > 1:
    comment = Path(sys.argv[1]).read_text(encoding="utf-8")
    if record.rstrip("\n") != comment.rstrip("\n"):
        sys.exit("V1: driver-ticket comment differs from the recorded findings")
    print("V1: driver-ticket comment matches")
print("V1: six dated vendor findings and disposition present")
