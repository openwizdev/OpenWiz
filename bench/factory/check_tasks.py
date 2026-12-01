import argparse
import ast
import hashlib
import json
import re
import shlex
import sys
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
DEFS = json.loads((HERE.parents[1] / "contracts" / "factory-bench.v1.schema.json").read_text(encoding="utf-8"))["$defs"]
PERMISSIVE = DEFS["licence"]["enum"]
COMMIT = re.compile(DEFS["commit"]["pattern"])
ID = re.compile(DEFS["id"]["pattern"])
URL = re.compile(DEFS["url"]["pattern"])
OFFLINE_MODULES = {
    "base64", "binascii", "bisect", "collections", "contextlib", "copy", "csv", "dataclasses", "datetime", "decimal",
    "difflib", "enum", "fnmatch", "fractions", "functools", "glob", "gzip", "hashlib", "heapq", "io", "itertools",
    "json", "math", "operator", "os", "pathlib", "random", "re", "runpy", "shutil", "sqlite3", "stat", "statistics",
    "string", "struct", "subprocess", "sys", "tempfile", "textwrap", "time", "traceback", "typing", "unicodedata",
    "zipfile",
}
PYTHON_FLAGS = {"-I", "-B", "-E", "-s", "-S"}
NETWORK = re.compile(r"\b(?:https?|ftp|wss?|ssh|git)://|\b(?:curl|wget|ssh|scp|sftp|rsync|telnet|netcat|ncat)\b"
                     r"|\b(?:pip3?|uv|npm|npx|yarn|pnpm|apt|apt-get|brew|cargo|gem|go)\s+(?:install|add|get|fetch|pip)\b"
                     r"|\bgit\s+(?:clone|fetch|pull|push|ls-remote|submodule)\b")
CREDENTIAL = re.compile(r"\b[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)[A-Z0-9_]*\b|\bgh\s+auth\b")


def set_hash(task_set):
    canonical = json.dumps(task_set, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def unique_pairs(pairs):
    keys = [key for key, _ in pairs]
    repeated = sorted({key for key in keys if keys.count(key) > 1})
    if repeated:
        raise ValueError(f"key {repeated[0]!r} appears twice")
    return dict(pairs)


def text(value):
    return isinstance(value, str) and value != ""


def whole(value):
    return type(value) is int and value >= 1


def schema_problem(task):
    for path, rule in (((), "task"), (("source",), "source"), (("judge",), DEFS["task"]["properties"]["judge"]),
                       (("caps",), DEFS["task"]["properties"]["caps"])):
        value = task
        for key in path:
            value = value.get(key)
        where = ".".join(path) + "." if path else ""
        if not isinstance(value, dict):
            return f'"{where.rstrip(".")}" must be an object'
        rule = DEFS[rule] if isinstance(rule, str) else rule
        extra = sorted(set(value) - set(rule["properties"]))
        if extra:
            return f'unexpected field "{where}{extra[0]}"'
        missing = [key for key in rule["required"] if key not in value]
        if missing:
            return f'missing field "{where}{missing[0]}"'
    source, judge, caps = task["source"], task["judge"], task["caps"]
    if not (isinstance(task["id"], str) and ID.match(task["id"])):
        return '"id" must be lowercase letters and digits with single hyphens'
    if not (text(source["product"]) and text(task["instruction"]) and text(task["start"]) and text(judge["run"])):
        return '"source.product", "instruction", "start" and "judge.run" must each be nonempty text'
    if not (isinstance(source["repository"], str) and URL.match(source["repository"])):
        return '"source.repository" must be the public https URL of the upstream repository'
    if not (isinstance(source["commit"], str) and COMMIT.match(source["commit"])):
        return f"source commit {json.dumps(source['commit'])} is not pinned to a full 40-character commit"
    if source["licence"] not in PERMISSIVE:
        return (f"licence {json.dumps(source['licence'])} is not on the permissive list "
                f"({', '.join(PERMISSIVE)})")
    if not (whole(judge["timeout"]) and whole(caps["wall_minutes"]) and whole(caps["tokens"])):
        return '"judge.timeout", "caps.wall_minutes" and "caps.tokens" must be whole numbers of at least 1'
    return None


def judge_script(run):
    try:
        argv = shlex.split(run)
    except ValueError:
        argv = []
    if len(argv) < 2 or argv[0] != "python3" or not set(argv[1:-1]) <= PYTHON_FLAGS:
        return None
    script = PurePosixPath(argv[-1])
    if script.is_absolute() or ".." in script.parts or script.suffix != ".py":
        return None
    return script


def judge_file_problem(path, data):
    try:
        source = data.decode("utf-8")
    except UnicodeDecodeError:
        return f"judge file {path} is not UTF-8 text, so it cannot be checked"
    found = NETWORK.search(source)
    if found:
        return f"the judge needs the network: {found.group(0)} in {path}"
    found = CREDENTIAL.search(source)
    if found:
        return f"the judge needs a credential: {found.group(0)} in {path}"
    if path.suffix != ".py":
        return None
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return f"judge file {path} is not Python that can be checked"
    for node in ast.walk(tree):
        names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                 else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
        for name in names:
            if name.split(".")[0] not in OFFLINE_MODULES:
                return f"the judge imports {name.split('.')[0]}, which is not on the offline module list, in {path}"
        if isinstance(node, ast.Name) and node.id == "__import__" or isinstance(node, ast.Attribute) \
                and node.attr == "__import__":
            return f"the judge imports by name in {path}"
    return None


def check_task(task, root, notice):
    reason = schema_problem(task)
    if reason:
        return reason
    source = task["source"]
    start = PurePosixPath(task["start"])
    folder = (root / task["start"]).resolve()
    if start.is_absolute() or not folder.is_relative_to(root.resolve()):
        return f"starting folder {task['start']} is outside the task set's folder"
    if folder.parent == root.resolve():
        return f"starting folder {task['start']} must sit in its own task folder, beside its judge"
    if not folder.is_dir():
        return f"starting folder {task['start']} is missing"
    task_notice = folder / "NOTICE.md"
    if not task_notice.is_file():
        return f"{task['start']}/NOTICE.md is missing"
    if not all(value in task_notice.read_text(encoding="utf-8", errors="replace")
               for value in (source["product"], source["repository"], source["commit"], source["licence"])):
        return f"{task['start']}/NOTICE.md does not name its product, repository, commit and licence"
    if not any(f"`{task['id']}`" in line and source["product"] in line and source["licence"] in line
               for line in notice):
        return "the set's NOTICE.md does not name it with its product and licence"
    script = judge_script(task["judge"]["run"])
    if script is None:
        return "the judge must be python3 and one script beside the starting files, as python3 [-I] <script>.py"
    task_folder = folder.parent
    if (task_folder / script).resolve().is_relative_to(folder):
        return f"the judge script {script} sits in the starting files, where a builder would read it"
    if not (task_folder / script).is_file() or not (task_folder / script).resolve().is_relative_to(task_folder):
        return f"the judge script {script} is missing beside {task['start']}"
    found = NETWORK.search(task["judge"]["run"]) or CREDENTIAL.search(task["judge"]["run"])
    if found:
        return f"the judge command needs the network or a credential: {found.group(0)}"
    judge_files = (path for path in task_folder.rglob("*") if not path.is_relative_to(folder))
    for path in sorted(p for p in judge_files if p.is_file() or p.is_symlink()):
        relative = path.relative_to(task_folder)
        if path.is_symlink():
            return f"judge file {relative} is a link, so it cannot be checked"
        reason = judge_file_problem(relative, path.read_bytes())
        if reason:
            return reason
    return None


def check(path):
    try:
        task_set = json.loads(path.read_bytes().decode("utf-8"), object_pairs_hook=unique_pairs)
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return [f"{path.name}: is not readable UTF-8 JSON with unique keys ({error})"], None
    rule = DEFS["task_set"]
    if not (isinstance(task_set, dict) and set(task_set) == set(rule["properties"])
            and task_set["schema"] == DEFS["schema"]["const"] and text(task_set["name"])
            and isinstance(task_set["tasks"], list) and task_set["tasks"]):
        return [f'{path.name}: must hold exactly "schema": "{DEFS["schema"]["const"]}", a "name" and a nonempty '
                '"tasks" list'], None
    notice_path = path.parent / "NOTICE.md"
    notice = notice_path.read_text(encoding="utf-8", errors="replace").splitlines() if notice_path.is_file() else []
    problems, seen = [], set()
    for n, task in enumerate(task_set["tasks"]):
        label = task.get("id") if isinstance(task, dict) and isinstance(task.get("id"), str) and ID.match(task["id"]) \
            else f"tasks[{n}]"
        if not isinstance(task, dict):
            problems.append(f"{label}: must be an object")
            continue
        if label in seen:
            problems.append(f"{label}: the id appears twice")
            continue
        seen.add(label)
        reason = check_task(task, path.parent, notice)
        if reason:
            problems.append(f"{label}: {reason}")
    return problems, task_set


def main(argv):
    parser = argparse.ArgumentParser(description="Check the factory bench task set and print its hash.")
    parser.add_argument("tasks", nargs="?", default=str(HERE / "tasks.v1.json"), help="the task set file")
    args = parser.parse_args(argv)
    problems, task_set = check(Path(args.tasks))
    if problems:
        print("\n".join(problems))
        return 1
    print(f"check-tasks: ok, {len(task_set['tasks'])} tasks, hash {set_hash(task_set)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
