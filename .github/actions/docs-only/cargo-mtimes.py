#!/usr/bin/env python3
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

MANIFEST = Path("target/.openwiz-mtimes.json")
SCOPE = ("Cargo.toml", "Cargo.lock", "crates", "tests", "contracts")


def git_paths(root, *args):
    present = [p for p in SCOPE if (root / p).exists()]
    if not present:
        return b""
    proc = subprocess.run(
        ["git", "-C", str(root), *args, "--", *present],
        capture_output=True,
    )
    return proc.stdout if proc.returncode == 0 else None


def tracked_blobs(root):
    blobs = {}
    raw = git_paths(root, "ls-files", "-s", "-z")
    if raw is None:
        return {}
    for entry in raw.split(b"\0"):
        if not entry or b"\t" not in entry:
            continue
        meta, rel = entry.split(b"\t", 1)
        parts = meta.decode("ascii", "ignore").split()
        if len(parts) >= 2 and parts[0] in ("100644", "100755"):
            blobs[rel.decode("utf-8", "surrogateescape")] = parts[1]
    return blobs


def dirty_paths(root):
    raw = git_paths(root, "diff", "--name-only", "-z")
    if raw is None:
        return None
    return {p.decode("utf-8", "surrogateescape") for p in raw.split(b"\0") if p}


def load_manifest(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("files"), dict):
        return {}
    valid = {}
    for rel, pair in data["files"].items():
        if (isinstance(rel, str) and isinstance(pair, list) and len(pair) == 2
                and isinstance(pair[0], str) and type(pair[1]) is int and pair[1] > 0):
            valid[rel] = (pair[0], pair[1])
    return valid


def save_manifest(path, files):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"version": 1, "files": files}, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sync(root):
    manifest = root / MANIFEST
    cached = load_manifest(manifest)
    blobs = tracked_blobs(root)
    dirty = dirty_paths(root)
    restored = 0
    recorded = {}
    for rel, oid in sorted(blobs.items()):
        target = root / rel
        if not target.is_file() or target.is_symlink():
            continue
        entry = cached.get(rel)
        if dirty is not None and rel not in dirty and entry is not None and entry[0] == oid:
            os.utime(target, ns=(entry[1], entry[1]))
            restored += 1
        recorded[rel] = [oid, target.stat().st_mtime_ns]
    save_manifest(manifest, recorded)
    print(f"cargo-mtimes: restored {restored} of {len(recorded)} tracked file(s)")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description="Preserve content-verified mtimes for Cargo cache hits.")
    parser.add_argument("--root", default=".", help="repository root")
    args = parser.parse_args(argv)
    return sync(Path(args.root).resolve())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
