from pathlib import Path
import re
import sys

record = Path(sys.argv[1])
assert record.is_file(), "V1: Codex Cloud API-check record is absent"
lines = record.read_text(encoding="utf-8").splitlines()
assert len(lines) == 8, "V1: expected a marker, a result and exactly six findings"
assert lines[0] == "openwiz:api-check v1", "V1: invalid record marker"
assert lines[1].startswith("result: later: ") and lines[1][15:].strip(), (
    "V1: expected a later result with a reason"
)
findings = ("start", "wake", "stop", "running", "cost", "login")
for key, line in zip(findings, lines[2:]):
    assert line.startswith(f"{key}: "), f"V1: expected {key} finding"
    assert re.search(r"https://\S+ \(read \d{4}-\d{2}-\d{2}\)$", line), (
        f"V1: {key} needs a dated source"
    )
print("V1: later result and six dated findings")
