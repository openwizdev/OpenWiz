#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

TARGET_REL = Path("crates/core/src/models/mod.rs")
BRANCH = "chore/model-catalogue-update"
MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")
EFFORT_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
PROVIDERS = ("claude-code", "codex")
DEFAULT_EFFORTS = {
    "claude-code": ["low", "medium", "high", "max"],
    "codex": ["low", "medium", "high", "xhigh"],
}
CATALOGUE_RE = re.compile(
    r"(pub const MODEL_CATALOGUE: &\[CatalogueEntry\] = &\[\n)(.*?)(\n\];)",
    re.S,
)
ENTRY_RE = re.compile(
    r'CatalogueEntry \{\s*'
    r'provider: "([^"]+)",\s*'
    r'model: "([^"]+)",\s*'
    r'display_name: "([^"]+)",\s*'
    r'efforts: &\[([^\]]*)\],\s*'
    r'\}',
    re.S,
)
LIVE_URLS = {
    "claude-code": "https://api.anthropic.com/v1/models",
    "codex": "https://api.openai.com/v1/models",
}


class Refused(Exception):
    pass


def rust_escape(value):
    return value.replace("\\", "\\\\").replace('"', '\\"')


def valid_model_id(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and MODEL_ID_RE.fullmatch(value) is not None


def valid_efforts(values, provider):
    if values is None:
        return list(DEFAULT_EFFORTS[provider])
    if not isinstance(values, list) or not values:
        raise Refused(f"invalid efforts for {provider}")
    out = []
    for item in values:
        if not isinstance(item, str) or not EFFORT_ID_RE.fullmatch(item):
            raise Refused(f"invalid effort id: {item!r}")
        if item not in out:
            out.append(item)
    return out


def parse_existing(text):
    match = CATALOGUE_RE.search(text)
    if match is None:
        raise Refused("MODEL_CATALOGUE block not found")
    entries = []
    for m in ENTRY_RE.finditer(match.group(2)):
        efforts = re.findall(r'"([^"]+)"', m.group(4))
        entries.append({
            "provider": m.group(1),
            "model": m.group(2),
            "display_name": m.group(3),
            "efforts": efforts,
        })
    if not entries:
        raise Refused("MODEL_CATALOGUE block is empty")
    return match, entries


def normalize_provider_rows(provider, raw):
    if isinstance(raw, dict) and isinstance(raw.get("data"), list):
        raw = raw["data"]
    if not isinstance(raw, list) or not raw:
        raise Refused(f"empty or invalid model list for {provider}")
    rows = []
    for item in raw:
        if not isinstance(item, dict):
            raise Refused(f"model entry for {provider} must be an object")
        model = item.get("model") or item.get("id")
        if not valid_model_id(model):
            raise Refused(f"invalid model id for {provider}: {model!r}")
        display = item.get("display_name") or item.get("displayName") or model
        if not isinstance(display, str) or not display.strip() or "\n" in display or "\r" in display:
            raise Refused(f"invalid display name for {model}")
        efforts = valid_efforts(item.get("efforts"), provider)
        rows.append({
            "provider": provider,
            "model": model,
            "display_name": display.strip(),
            "efforts": efforts,
        })
    return rows


def load_fixture(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"unreadable fixture: {type(exc).__name__}") from exc
    if not isinstance(data, dict) or not any(p in data for p in PROVIDERS):
        raise Refused("fixture must include at least one supported provider")
    out = []
    for provider in PROVIDERS:
        if provider in data:
            out.extend(normalize_provider_rows(provider, data[provider]))
    return out


def fetch_live_json(url, headers):
    if not url.startswith("https://"):
        raise Refused("live catalogue source must use https")
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status != 200:
                raise Refused(f"HTTP {resp.status}")
            body = resp.read(2_097_152)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise Refused(f"live fetch failed: {type(exc).__name__}") from exc
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise Refused("live response was not valid JSON") from exc


def load_live():
    out = []
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if anthropic_key:
        raw = fetch_live_json(
            LIVE_URLS["claude-code"],
            {"x-api-key": anthropic_key, "anthropic-version": "2023-06-01"},
        )
        out.extend(normalize_provider_rows("claude-code", raw))
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if openai_key:
        raw = fetch_live_json(
            LIVE_URLS["codex"],
            {"Authorization": f"Bearer {openai_key}"},
        )
        out.extend(normalize_provider_rows("codex", raw))
    if not out:
        raise Refused("no live provider credentials configured")
    return out


def render_entries(entries):
    blocks = []
    for e in entries:
        efforts = ", ".join(f'"{rust_escape(lvl)}"' for lvl in e["efforts"])
        blocks.append(
            "    CatalogueEntry {\n"
            f'        provider: "{rust_escape(e["provider"])}",\n'
            f'        model: "{rust_escape(e["model"])}",\n'
            f'        display_name: "{rust_escape(e["display_name"])}",\n'
            f"        efforts: &[{efforts}],\n"
            "    },"
        )
    return "\n".join(blocks)


def merge_catalogue(existing, incoming):
    merged = [dict(e, efforts=list(e["efforts"])) for e in existing]
    by_key = {(e["provider"], e["model"]): e for e in merged}
    added = []
    for row in incoming:
        key = (row["provider"], row["model"])
        if key not in by_key:
            merged.append(row)
            by_key[key] = row
            added.append(row["model"])
    return merged, added


def write_atomic(path, text):
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def open_pr(repo, added):
    git = lambda *args: subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    )
    git("checkout", "-B", BRANCH)
    git("add", str(TARGET_REL))
    git("commit", "-m", f"chore(models): add {', '.join(added)} to model catalogue")
    git("push", "-u", "origin", BRANCH)
    listed = subprocess.run(
        ["gh", "pr", "list", "--head", BRANCH, "--state", "open", "--json", "url"],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    existing = json.loads(listed.stdout or "[]")
    if existing:
        return existing[0].get("url", "")
    body = "Adds newly published models to OpenWiz's built-in catalogue:\n\n" + "\n".join(
        f"- `{m}`" for m in added
    )
    created = subprocess.run(
        [
            "gh",
            "pr",
            "create",
            "--head",
            BRANCH,
            "--title",
            f"chore(models): update model catalogue ({len(added)} added)",
            "--body",
            body,
        ],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    return created.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description="Check published model lists and update OpenWiz's catalogue.")
    parser.add_argument("--repo", default=".", help="Repository root containing crates/core/src/models/mod.rs")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture", help="Offline JSON fixture of provider model lists")
    group.add_argument("--live", action="store_true", help="Fetch published provider model lists over HTTPS")
    parser.add_argument("--open-pr", action="store_true", help="Commit, push and open a PR when models are added")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    target = repo / TARGET_REL
    if not target.is_file():
        raise Refused(f"missing {TARGET_REL}")
    before = target.read_text(encoding="utf-8")
    match, existing = parse_existing(before)
    incoming = load_fixture(args.fixture) if args.fixture else load_live()
    merged, added = merge_catalogue(existing, incoming)
    after = before[: match.start(2)] + render_entries(merged) + before[match.end(2) :]
    if not added or after == before:
        print(json.dumps({"changed": False, "added": []}))
        return
    write_atomic(target, after)
    pr_url = open_pr(repo, added) if args.open_pr else None
    print(json.dumps({"changed": True, "added": added, "pr": pr_url}))


if __name__ == "__main__":
    try:
        main()
    except (Refused, subprocess.SubprocessError) as error:
        message = str(error) if isinstance(error, Refused) else type(error).__name__
        print(f"model-catalogue: refused: {message}", file=sys.stderr)
        sys.exit(1)
