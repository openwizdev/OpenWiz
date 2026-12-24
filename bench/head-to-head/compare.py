import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median

TASKS = Path(__file__).parents[1] / "factory/tasks.v1.json"
COMMIT = r"[0-9a-f]{40}"
URL = r"https://[^/\s@?#]+/[^\s?#]+"
FIELDS = ("result", "wall_minutes", "tokens", "attempts")
METRICS = ("passes", "wall_minutes", "tokens", "attempts")


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def read(path):
    if not path.is_file():
        raise ValueError
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def index(path, digest, ids):
    data = read(path)
    if (not isinstance(data, dict) or set(data) != {"schema", "version", "commit", "hash", "tasks"}
            or data["schema"] != "openwiz.factory-bench.v1"
            or not matches(r"[0-9][A-Za-z0-9.+-]*", data["version"])
            or not matches(COMMIT, data["commit"]) or not isinstance(data["tasks"], list)):
        raise ValueError
    if data["hash"] != digest:
        raise ValueError("task set mismatch")
    rows = {}
    for row in data["tasks"]:
        if (not isinstance(row, dict) or row.keys() - {"id", "link", *FIELDS}
                or "link" not in row or not isinstance(row.get("id"), str)
                or (row["link"] is not None and not matches(URL, row["link"]))):
            raise ValueError
        key = row["id"]
        if key not in ids or key in rows:
            raise ValueError("unexpected or duplicate task")
        rows[key] = row
    return rows


def valid(field, value):
    if field == "result":
        return matches(r"pass|fail|unproved: [^\s][^\r\n]*", value)
    if field == "wall_minutes":
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    return type(value) is int and value >= (1 if field == "tokens" else 0)


def summarize(rows, field):
    values = [row.get(field) for row in rows]
    if not all(valid(field, value) for value in values):
        return "unknown: missing or invalid " + field
    if field == "result":
        return values.count("pass")
    if field == "wall_minutes":
        value = median(values)
        if not math.isfinite(value):
            raise ValueError
        return value
    return sum(values)


def compare(single, fleet):
    tasks = read(TASKS)
    canonical = json.dumps(tasks, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    ids = {task["id"] for task in tasks["tasks"]}
    arms = [index(path, digest, ids) for path in (single, fleet)]
    count = {"compared": 0, "total": len(ids)}
    if any(arm.keys() != ids for arm in arms):
        return digest, count, dict.fromkeys(METRICS, "unknown: missing task")
    if any(not valid("attempts", row.get("attempts")) for arm in arms for row in arm.values()):
        return digest, count, dict.fromkeys(METRICS, "unknown: missing or invalid attempts")
    paired = [key for key in ids if all(arm[key]["attempts"] for arm in arms)]
    if not paired:
        return digest, count, dict.fromkeys(METRICS, "unknown: no paired attempts")
    count["compared"] = len(paired)
    metrics = {}
    for metric, field in zip(METRICS, FIELDS):
        left, right = (summarize([arm[key] for key in paired], field) for arm in arms)
        metrics[metric] = f"single: {left} · fleet: {right}"
    return digest, count, metrics


def main():
    parser = argparse.ArgumentParser(description="Compare two local factory-bench.v1 result files.", allow_abbrev=False)
    parser.add_argument("single", type=Path)
    parser.add_argument("fleet", type=Path)
    parser.add_argument("--results-commit", required=True)
    parser.add_argument("--link", required=True)
    args = parser.parse_args()
    if not matches(COMMIT, args.results_commit):
        parser.error("invalid results commit")
    if not matches(URL, args.link) or re.search("saved|cheaper|faster", args.link, re.I):
        parser.error("invalid receipt link")
    try:
        digest, count, metrics = compare(args.single, args.fleet)
        print(json.dumps({
            "schema": "openwiz.head-to-head.v1", "hash": digest,
            "results_commit": args.results_commit, "link": args.link,
            "method": "Paired attempts under identical caps. Count passes, take median wall minutes and sum tokens and attempts.",
            "tasks": count, "metrics": metrics,
        }, ensure_ascii=False, indent=2))
    except (OSError, KeyError, TypeError, ValueError, RecursionError, OverflowError) as error:
        if str(error) in ("task set mismatch", "unexpected or duplicate task"):
            parser.error(str(error))
        parser.error("unreadable or invalid local data")


if __name__ == "__main__":
    main()
