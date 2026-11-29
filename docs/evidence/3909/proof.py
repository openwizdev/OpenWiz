#!/usr/bin/env python3
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
PACKS = ROOT / "personas"
CHECKER = ROOT / "tools" / "personas" / "check_personas.py"
MINE = ("plain-engineer", "product-manager", "staff-engineer")
FILES = ("persona.json", "theme.json")
REVIEWED_VOICES_IN_PINNED_SPEECH_README = {"formant-low", "formant-steady", "formant-bright"}
failures = []


def claim(ok, message):
    if not ok:
        failures.append(message)


def check(folder):
    result = subprocess.run([sys.executable, "-I", str(CHECKER), str(folder)], capture_output=True, text=True, check=False)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def luminance(colour):
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first, second):
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


with tempfile.TemporaryDirectory() as temp:
    copy = Path(temp) / "packs"
    copy.mkdir()
    for slug in MINE:
        if (PACKS / slug).is_dir():
            shutil.copytree(PACKS / slug, copy / slug)
    claim(check(copy) == (0, "persona packs: 3 valid", ""), "the three pro-style packs must pass the pack check on their own")

    if all((copy / slug / name).is_file() for slug in MINE for name in FILES):
        before = {(slug, name): (PACKS / slug / name).read_bytes() for slug in MINE for name in FILES}
        theme, saved = copy / "product-manager" / "theme.json", Path(temp) / "saved-theme.json"
        theme.rename(saved)
        code, out, err = check(copy)
        claim((code, out, err) == (1, "", "persona pack 2: invalid or unreadable theme.json"), "a pack missing its theme must be refused")
        saved.rename(theme)
        claim(check(copy)[0] == 0, "the retry on the restored pack must pass")
        after = {(slug, name): (copy / slug / name).read_bytes() for slug in MINE for name in FILES}
        claim(after == before, "the refusal and the retry must leave every pack file byte-identical")

rows = (PACKS / "README.md").read_text(encoding="utf-8").splitlines()
names = [doc.get("name") for doc in (read(path) for path in sorted(PACKS.glob("*/persona.json"))) if isinstance(doc, dict)]


def inspect(slug, persona, theme):
    claim(persona["family"] == "pro", f"{slug}: the family must be pro")
    claim(persona["speech"]["voice_id"] in REVIEWED_VOICES_IN_PINNED_SPEECH_README, f"{slug}: the voice must be a reviewed local preset")
    claim(names.count(persona["name"]) == 1, f"{slug}: the display name must be unique among the shipped packs")
    row = f"| [{slug}]({slug}/) | {persona['name']} | Pro | {persona['vibe']} |"
    claim(rows.count(row) == 1, f"{slug}: the inventory needs exactly one row with its name and vibe")
    claim(sorted(theme["sounds"]) == ["needs_you", "status"], f"{slug}: the theme must supply both cues")
    claim(all(0 < cue["gain"] <= 0.06 for cue in theme["sounds"].values()), f"{slug}: cues must be audible and subtle")
    claim(len(theme["room"]["palette"]) == 3, f"{slug}: the room needs its three-colour palette")
    for mode in ("light", "dark"):
        tokens = theme[mode]
        for back in ("background", "surface"):
            claim(contrast(tokens["text"], tokens[back]) >= 7, f"{slug}: {mode} text on {back} needs contrast 7")
            for front in ("muted", "accent"):
                claim(contrast(tokens[front], tokens[back]) >= 4.5, f"{slug}: {mode} {front} on {back} needs contrast 4.5")


for slug in MINE:
    try:
        inspect(slug, read(PACKS / slug / "persona.json"), read(PACKS / slug / "theme.json"))
    except (KeyError, TypeError, ValueError, AttributeError):
        claim(False, f"{slug}: persona.json and theme.json must both be readable in the contract's shape")

for message in failures:
    print(f"FAIL: {message}")
if failures:
    sys.exit(1)
print("#3909: 3 pro-style packs valid, listed once, readable in both modes; failed read refused and retry kept every byte")
