import struct
from pathlib import Path


def verify(path, width):
    if not path.is_file():
        raise AssertionError(f"{path.name}: target PNG is missing")
    with path.open("rb") as image:
        header = image.read(24)
    if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR":
        raise AssertionError(f"{path.name}: invalid PNG header")
    actual, height = struct.unpack(">II", header[16:])
    if actual != width or height == 0:
        raise AssertionError(f"{path.name}: expected width {width}, got {actual} × {height}")
    print(f"{path.name}: {actual} × {height} PNG")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2] / "drivers" / "visuals"
    try:
        verify(root / "driver-suggestion-phone.png", 390)
        verify(root / "driver-suggestion-desktop.png", 1440)
    except AssertionError as error:
        raise SystemExit(str(error)) from None
