import json
from pathlib import Path
import re
import sys


def require(condition, message):
    if not condition:
        sys.exit(f"V1: {message}")


record = Path("docs/drivers/api-checks/google-jules.md")
require(record.is_file(), "Google Jules API-check record is missing")
body = record.read_text(encoding="utf-8")
lines = body.splitlines()
marker = "openwiz:api-check v1"
require(len(lines) == 8 and lines[0] == marker, "expected the marker and seven fields")
result = "result: later: "
require(lines[1].startswith(result) and lines[1].removeprefix(result).strip(),
        "expected later with a reason")
for field, line in zip(("start", "wake", "stop", "running", "cost", "login"), lines[2:]):
    require(line.startswith(f"{field}: "), f"expected the {field} finding in order")
    finding, separator, sources = line.partition(" — ")
    require(separator and finding[len(field) + 2:].strip(), f"expected text and sources for {field}")
    for source in sources.split(", "):
        require(
            re.fullmatch(
                r"https://(?:developers\.google\.com/jules/|jules\.google/docs/)\S+ \(read \d{4}-\d{2}-\d{2}\)",
                source,
            ),
            f"expected a dated Google Jules source for {field}",
        )

require(len(sys.argv) == 2, "expected a saved read of the driver-ticket comments")
try:
    pages = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except (OSError, ValueError):
    sys.exit("V1: could not read the driver-ticket comments")
require(isinstance(pages, list) and pages and all(isinstance(page, list) for page in pages),
        "driver-ticket comments were not returned as pages")
comments = [comment for page in pages for comment in page]
require(all(isinstance(comment, dict) and isinstance(comment.get("body"), str)
            for comment in comments), "expected comment objects with text bodies")
records = [comment["body"] for comment in comments if comment["body"].splitlines()[:1] == [marker]]
require(len(records) == 1, "expected exactly one driver-ticket record")
require(records[0].removesuffix("\n") == body.removesuffix("\n"),
        "driver-ticket comment differs from the file")
print("V1: six dated findings and one matching driver-ticket comment")
