import argparse
import datetime
import http.client
import importlib.metadata
import json
import math
import os
import re
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

WIZSKILLS_COMMIT = "cf2abfe13020661b47c47adb71afa993caaf16bf"
MARGIN_FILE = Path(__file__).resolve().parents[2] / "contracts/context-window.v1.margin.json"
CLAUDE_MODEL = "claude-opus-5-5"
CLAUDE_COUNTER = f"Anthropic /v1/messages/count_tokens ({CLAUDE_MODEL}, one user message per sample)"
GPT_ENCODING = "o200k_base"
SYNTHETIC = (
    "# Project instructions\nRun the tests before you make a commit. Keep the existing files.\n",
    "# Règles du projet\nVérifiez les tests. 保存结果。\n",
    "# Build\n```sh\npython3 -m unittest discover -s tests\n```\n",
)


def public_samples():
    git = ["git", "--no-replace-objects", "-C", str(Path.home() / ".wizskills")]
    try:
        tree = subprocess.check_output(
            [*git, "ls-tree", "-r", "-z", WIZSKILLS_COMMIT, "--", "skills"],
            stderr=subprocess.DEVNULL, timeout=30,
        )
        paths = []
        for row in tree.split(b"\0"):
            if not row:
                continue
            entry, name = row.split(b"\t", 1)
            if re.fullmatch(rb"skills/[a-z0-9-]+/SKILL\.md", name):
                if not entry.startswith(b"100644 blob "):
                    raise ValueError("a pinned skill is not a regular text file")
                paths.append(name.decode("ascii"))
        if not paths:
            raise ValueError("no skill texts in the pinned WizSkills commit")
        public = tuple(subprocess.check_output(
            [*git, "show", f"{WIZSKILLS_COMMIT}:{path}"],
            stderr=subprocess.DEVNULL, timeout=30,
        ).decode("utf-8") for path in paths)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ValueError("could not read the pinned public WizSkills commit") from None
    return public + SYNTHETIC


def gpt_counter():
    import tiktoken

    encoding = tiktoken.get_encoding(GPT_ENCODING)
    return (f"OpenAI tiktoken {importlib.metadata.version('tiktoken')} ({GPT_ENCODING})",
            lambda text: len(encoding.encode_ordinary(text)))


def count_claude(key, text):
    connection = http.client.HTTPSConnection("api.anthropic.com", timeout=30)
    try:
        connection.request("POST", "/v1/messages/count_tokens", json.dumps({
            "model": CLAUDE_MODEL,
            "messages": [{"role": "user", "content": text}],
        }), {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"Anthropic token counter returned HTTP {response.status}")
        raw = response.read(8193)
        if len(raw) > 8192:
            raise ValueError("Anthropic token counter returned an oversized response")
        doc = json.loads(raw)
        return doc.get("input_tokens") if isinstance(doc, dict) else None
    except (OSError, http.client.HTTPException, UnicodeError, json.JSONDecodeError):
        raise ValueError("Anthropic token counter returned an unreadable response") from None
    finally:
        connection.close()


def measure(samples, counters, date):
    estimates = [(text, (len(text.encode("utf-8")) + 3) // 4) for text in samples]
    if not estimates or any(not estimate for _, estimate in estimates):
        raise ValueError("calibration requires nonempty samples")
    families = {"claude": {"status": "unmeasured"}, "gpt": {"status": "unmeasured"}}
    for family, (name, count) in counters.items():
        deviations = []
        for text, estimate in estimates:
            actual = count(text)
            if type(actual) is not int or actual <= 0:
                raise ValueError(f"{family} counter did not return a positive integer")
            deviations.append(Fraction((actual - estimate) * 100, estimate))
        families[family] = {
            "status": "measured",
            "low_percent": math.floor(min(deviations)),
            "high_percent": math.ceil(max(deviations)),
            "measured_on": date.isoformat(),
            "counter": name,
        }
    return {"schema": "openwiz.context-window-margin.v1", "families": families}


def current_margin():
    if MARGIN_FILE.is_symlink():
        raise ValueError("the margin file must not be a symlink")
    try:
        return MARGIN_FILE.read_bytes()
    except FileNotFoundError:
        return None


def save(doc, previous):
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=MARGIN_FILE.parent,
                                         prefix=".context-margin-", delete=False) as stream:
            pending = Path(stream.name)
            stream.write(json.dumps(doc, indent=2) + "\n")
        if current_margin() != previous:
            raise ValueError("the margin file changed during calibration")
        os.replace(pending, MARGIN_FILE)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def run(*, gpt_only, write):
    if gpt_only and write:
        raise ValueError("the GPT-only preview cannot write the margin file")
    key = os.environ.get("ANTHROPIC_API_KEY") if not gpt_only else None
    if not gpt_only and not key:
        raise ValueError("ANTHROPIC_API_KEY is required for a complete calibration")
    previous = current_margin() if write else None
    samples = public_samples()
    counters = {"gpt": gpt_counter()}
    if key:
        counters["claude"] = (CLAUDE_COUNTER, lambda text: count_claude(key, text))
    doc = measure(samples, counters, datetime.datetime.now(datetime.timezone.utc).date())
    if write:
        save(doc, previous)
    return doc


def main():
    parser = argparse.ArgumentParser(description="Maintainer-only context-window calibration")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--gpt-only", action="store_true", help="preview the offline GPT band")
    mode.add_argument("--write", action="store_true", help="replace the margin file after both counters succeed")
    args = parser.parse_args()
    try:
        doc = run(gpt_only=args.gpt_only, write=args.write)
    except ValueError as error:
        parser.exit(1, f"context margin: {error}\n")
    except ImportError:
        parser.exit(1, "context margin: install OpenAI tiktoken in the maintainer environment\n")
    except OSError:
        parser.exit(1, "context margin: a required read or write failed\n")
    print(json.dumps(doc, indent=2))


if __name__ == "__main__":
    main()
