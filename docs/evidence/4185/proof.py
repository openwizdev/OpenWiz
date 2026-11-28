from pathlib import Path
import re
import struct

TARGETS = Path(__file__).resolve().parent.parent / "usage-view-target"


def main():
    errors = []
    readme = (TARGETS / "README.md").read_text(encoding="utf-8")
    for name, width in (("mobile.png", 390), ("desktop.png", 1440)):
        path = TARGETS / name
        if not path.is_file():
            errors.append(f"{name}: missing {width}px target")
        else:
            with path.open("rb") as image:
                header = image.read(24)
            if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
                errors.append(f"{name}: invalid PNG header")
            elif struct.unpack(">I", header[16:20])[0] != width:
                errors.append(f"{name}: expected width {width}px")
        if not re.search(r"\[[^\]\n]+\]\(\./" + re.escape(name) + r"\)", readme):
            errors.append(f"{name}: missing README link")
    if errors:
        raise AssertionError("B7 asset proof:\n" + "\n".join(errors))
    print("B7 asset proof: 390px and 1440px PNG widths and both README links pass")


if __name__ == "__main__":
    main()
