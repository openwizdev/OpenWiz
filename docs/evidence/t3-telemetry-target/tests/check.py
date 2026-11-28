from pathlib import Path
from struct import unpack


ROOT = Path(__file__).resolve().parent.parent
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
EXPECTED_CASES = {
    "New file": ("Off", "0"),
    "Enable in Settings": ("On", "1"),
    "Undo": ("Off", "1"),
    "Unavailable": ("Unavailable", "0"),
    "Owner chat": ("On", "1"),
    "GitHub comment": ("Off", "0"),
}


def check_images():
    for width in (390, 1440):
        for state in ("off", "unavailable"):
            name = f"telemetry-{state}-{width}.png"
            path = ROOT / name
            if not path.is_file():
                raise ValueError(f"missing Settings target: {name}")
            data = path.read_bytes()
            if not data.startswith(PNG_HEADER) or len(data) < 24:
                raise ValueError(f"invalid PNG header: {name}")
            actual_width, height = unpack(">II", data[16:24])
            if actual_width != width or height == 0:
                raise ValueError(f"{name}: expected width {width}, got {actual_width} × {height}")


def check_cases():
    path = ROOT / "cases.md"
    if not path.is_file():
        raise ValueError("missing synthetic Settings cases")
    cases = {}
    for line in path.read_text().splitlines():
        if not line.startswith("| ") or line.startswith(("| Case |", "| ---")):
            continue
        name, initial, input_text, state, outcome, writes = [
            cell.strip() for cell in line.strip("|").split("|")
        ]
        if name in cases or not all((initial, input_text, outcome)):
            raise ValueError(f"duplicate or incomplete Settings case: {name}")
        cases[name] = (state, writes)
    if cases != EXPECTED_CASES:
        raise ValueError("Settings cases differ from the expected row states or write counts")


if __name__ == "__main__":
    try:
        check_images()
        check_cases()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
    print("4 Settings images and 6 synthetic cases passed.")
