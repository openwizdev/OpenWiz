#!/usr/bin/env python3
import argparse
import re
import sys
from pathlib import Path

TEST_BINARY = re.compile(
    r"^(proof|checks|messaging|new_thread|fleet|loops|cli_agent)-[0-9a-f]{16}$"
)


def prune(target_dir, keep_paths):
    deps = target_dir / "debug" / "deps"
    if not deps.is_dir() or deps.is_symlink():
        print("rust-cache prune: removed 0 file(s), reclaimed 0.0 MiB")
        return 0
    keep = {Path(p).resolve() for p in keep_paths}
    groups = {}
    for entry in sorted(deps.iterdir()):
        if entry.is_symlink() or not entry.is_file():
            continue
        match = TEST_BINARY.fullmatch(entry.name)
        if match:
            groups.setdefault(match.group(1), []).append(entry)
    removed = 0
    reclaimed = 0
    for entries in groups.values():
        if keep:
            stale = [e for e in entries if e.resolve() not in keep]
        else:
            entries.sort(key=lambda p: p.stat().st_mtime_ns, reverse=True)
            stale = entries[1:]
        for item in stale:
            for victim in (item, item.with_name(item.name + ".d")):
                if victim.is_file() and not victim.is_symlink():
                    reclaimed += victim.stat().st_size
                    victim.unlink()
                    removed += 1
    print(f"rust-cache prune: removed {removed} file(s), reclaimed {reclaimed / 1048576:.1f} MiB")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description="Prune stale hashed openwiz-tests binaries from target/debug/deps.")
    parser.add_argument("--target", default="target", help="Cargo target directory")
    parser.add_argument("--keep", nargs="*", default=[], help="live test binary paths to keep")
    args = parser.parse_args(argv)
    return prune(Path(args.target), args.keep)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
