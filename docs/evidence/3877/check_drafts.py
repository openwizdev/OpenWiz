from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[3]
drafts = root / "docs/launch/0.2.0"
article = drafts / "dev-to.md"
thread = drafts / "x.md"

missing = [path.name for path in (article, thread) if not path.is_file()]
if missing:
    raise SystemExit(f"Missing launch drafts: {', '.join(missing)}")

with TemporaryDirectory() as directory:
    kit = Path(directory)
    for path in (article, thread):
        shutil.copyfile(path, kit / path.name)
    changelog = kit / "changelog.md"
    changelog.write_text("Synthetic release with no new feature claims.\n", encoding="utf-8")
    checked = subprocess.run(
        [sys.executable, "-I", root / "tools/launch/check_posts.py", kit,
         "--changelog", changelog],
        capture_output=True, text=True,
    )
    if checked.returncode:
        raise SystemExit(checked.stderr.strip())
    if checked.stdout.strip() != "Checked 2 launch post(s).":
        raise SystemExit("The launch checker did not check both drafts.")
    print(checked.stdout.strip())

commands = subprocess.run(
    [sys.executable, "-I", "tools/docs-commands/docs_commands.py", article.relative_to(root)],
    capture_output=True, text=True, cwd=root,
)
print(commands.stdout, end="")
outcomes = [line.partition(" ")[0] for line in commands.stdout.splitlines()]
if commands.returncode or outcomes != ["PASS", "SKIP"]:
    raise SystemExit("Expected one passing preflight and one documented live-only command.")
