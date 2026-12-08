import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
KIT = Path("docs/launch/0.2.0")
DRAFTS = ("show-hn.md", "product-hunt.md")

missing = [name for name in DRAFTS if not (ROOT / KIT / name).is_file()]
if missing:
    sys.exit(f"Missing launch drafts: {', '.join(missing)}")

subprocess.run(
    [sys.executable, "-I", "tools/launch/check_posts.py", str(KIT),
     "--changelog", "CHANGELOG.md"],
    cwd=ROOT,
    check=True,
)
