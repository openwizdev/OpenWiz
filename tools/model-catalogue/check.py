#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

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


def load_input(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"unreadable model list: {type(exc).__name__}") from exc
    if not isinstance(data, dict) or not any(p in data for p in PROVIDERS):
        raise Refused("input must include at least one supported provider")
    out = []
    for provider in PROVIDERS:
        if provider in data:
            out.extend(normalize_provider_rows(provider, data[provider]))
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


def git_run(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def ref_exists(repo, ref):
    return git_run(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False).returncode == 0


def is_ancestor(repo, ancestor, descendant):
    return git_run(repo, "merge-base", "--is-ancestor", ancestor, descendant, check=False).returncode == 0


def existing_branch_ref(repo):
    remote_ref = f"refs/remotes/origin/{BRANCH}"
    local_ref = f"refs/heads/{BRANCH}"
    has_remote = ref_exists(repo, remote_ref)
    has_local = ref_exists(repo, local_ref)
    if has_remote and has_local:
        candidate = local_ref if is_ancestor(repo, remote_ref, local_ref) else remote_ref
    elif has_remote:
        candidate = remote_ref
    elif has_local:
        candidate = local_ref
    else:
        return None
    if ref_exists(repo, "HEAD") and is_ancestor(repo, candidate, "HEAD"):
        return None
    return candidate


def read_catalogue(repo, target, base_ref):
    if base_ref is None:
        if not target.is_file():
            raise Refused(f"missing {TARGET_REL}")
        return target.read_text(encoding="utf-8")
    res = git_run(repo, "show", f"{base_ref}:{TARGET_REL.as_posix()}", check=False)
    if res.returncode != 0:
        raise Refused(f"missing {TARGET_REL} on {base_ref}")
    return res.stdout


def commit_local(repo, target, after, added, base_ref=None):
    checkout = ["checkout", "-B", BRANCH]
    if base_ref is not None:
        checkout.append(base_ref)
    git_run(repo, *checkout)
    write_atomic(target, after)
    git_run(repo, "add", str(TARGET_REL))
    git_run(repo, "commit", "-m", f"chore(models): add {', '.join(added)} to model catalogue")


def main():
    parser = argparse.ArgumentParser(description="Diff published provider model lists against OpenWiz's catalogue.")
    parser.add_argument("--repo", default=".", help="Repository root containing crates/core/src/models/mod.rs")
    parser.add_argument("--input", "--fixture", dest="input_path", required=True, help="JSON file of provider model lists")
    parser.add_argument("--commit", action="store_true", help="Commit the updated catalogue on a local update branch")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    target = repo / TARGET_REL
    incoming = load_input(args.input_path)
    base_ref = existing_branch_ref(repo) if args.commit else None
    before = read_catalogue(repo, target, base_ref)
    match, existing = parse_existing(before)
    merged, added = merge_catalogue(existing, incoming)
    after = before[: match.start(2)] + render_entries(merged) + before[match.end(2) :]
    if not added or after == before:
        print(json.dumps({"changed": False, "added": [], "branch": BRANCH, "title": "", "body": ""}))
        return
    if args.commit:
        commit_local(repo, target, after, added, base_ref=base_ref)
    else:
        write_atomic(target, after)
    title = f"chore(models): update model catalogue ({len(added)} added)"
    body = "Adds newly published models to OpenWiz's built-in catalogue:\n\n" + "\n".join(
        f"- `{m}`" for m in added
    )
    print(json.dumps({"changed": True, "added": added, "branch": BRANCH, "title": title, "body": body}))


if __name__ == "__main__":
    try:
        main()
    except (Refused, subprocess.SubprocessError) as error:
        message = str(error) if isinstance(error, Refused) else type(error).__name__
        print(f"model-catalogue: refused: {message}", file=sys.stderr)
        sys.exit(1)
