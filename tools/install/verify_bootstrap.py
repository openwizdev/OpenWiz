# SECURITY: Run this helper from a trusted location and retain exclusive control of the staging directory through installer execution.

import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


ENTRY = Path("tools/install/install")
REFUSAL = "fetch integrity refused: Install bootstrap: tools/install/install"


def require(condition: bool) -> None:
    if not condition:
        raise ValueError(REFUSAL)


def object_hash(kind: str, size: int):
    return hashlib.sha1(f"{kind} {size}\0".encode("ascii"))


def git_reader(metadata: Path):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_ALLOW_PROTOCOL="",
        GIT_NO_LAZY_FETCH="1",
    )

    def read(*args: str) -> bytes:
        return subprocess.run(
            ["git", "--no-replace-objects", f"--git-dir={metadata}", *args],
            env=env, check=True, capture_output=True,
        ).stdout

    return read


def read_object(git, kind: str, oid: str) -> bytes:
    contents = git("cat-file", kind, oid)
    digest = object_hash(kind, len(contents))
    digest.update(contents)
    require(digest.hexdigest() == oid)
    return contents


def check_blob(path: Path, mode: bytes, oid: str) -> None:
    info = path.lstat()
    if mode == b"120000":
        require(stat.S_ISLNK(info.st_mode))
        target = os.fsencode(os.readlink(path))
        digest = object_hash("blob", len(target))
        digest.update(target)
    else:
        require(mode in (b"100644", b"100755") and stat.S_ISREG(info.st_mode))
        require(bool(info.st_mode & stat.S_IXUSR) == (mode == b"100755"))
        digest = object_hash("blob", info.st_size)
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(65536), b""):
                digest.update(chunk)
    require(digest.hexdigest() == oid)


def check_tree(git, directory: Path, oid: str, *, root: bool = False) -> None:
    require(stat.S_ISDIR(directory.lstat().st_mode))
    children = {os.fsencode(path.name): path for path in directory.iterdir()}
    if root:
        require(children.pop(b".git", None) is not None)

    data = read_object(git, "tree", oid)
    offset = 0
    while offset < len(data):
        end = data.index(b"\0", offset)
        mode, name = data[offset:end].split(b" ", 1)
        raw_oid = data[end + 1:end + 21]
        require(len(raw_oid) == 20 and name in children)
        child = children.pop(name)
        if mode == b"40000":
            check_tree(git, child, raw_oid.hex())
        else:
            check_blob(child, mode, raw_oid.hex())
        offset = end + 21
    require(not children)


def verify(checkout: Path, commit: str, tree: str) -> None:
    require(all(re.fullmatch(r"[0-9a-f]{40}", pin) for pin in (commit, tree)))
    checkout = checkout.absolute()
    require(stat.S_ISDIR(checkout.lstat().st_mode))
    metadata = checkout / ".git"
    require(stat.S_ISDIR(metadata.lstat().st_mode))
    git = git_reader(metadata)
    require(git("rev-parse", "--verify", "HEAD") == commit.encode("ascii") + b"\n")
    commit_data = read_object(git, "commit", commit)
    require(commit_data.partition(b"\n")[0] == b"tree " + tree.encode("ascii"))
    check_tree(git, checkout, tree, root=True)

    for parent in (ENTRY.parent.parent, ENTRY.parent):
        require(stat.S_ISDIR((checkout / parent).lstat().st_mode))
    entry_mode = (checkout / ENTRY).lstat().st_mode
    require(stat.S_ISREG(entry_mode) and bool(entry_mode & stat.S_IXUSR))


def main(args: list[str]) -> int:
    try:
        require(len(args) == 3)
        verify(Path(args[0]), args[1], args[2])
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        print(REFUSAL, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
