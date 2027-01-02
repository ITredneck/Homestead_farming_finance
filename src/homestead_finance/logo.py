"""The farm's logo, for labels: one JPG or PNG in data/labels.

A PDF can hold either kind just as it is, so nothing has to redraw the picture.
"""

import struct
from dataclasses import dataclass
from pathlib import Path

from . import FarmError, db

KINDS = (".jpg", ".jpeg", ".png")


@dataclass
class Logo:
    width: int
    height: int
    about: str  # how the PDF should read the data
    data: bytes


def path() -> Path | None:
    folder = db.data_dir() / "labels"
    found = [p for p in folder.glob("*") if p.stem.lower() == "logo" and p.suffix.lower() in KINDS]
    return min(found, default=None)


def save(source: Path) -> Path:
    """Copy a picture in as the logo, in place of any earlier one."""
    source = source.expanduser()
    read(source)
    data = source.read_bytes()
    target = db.data_dir() / "labels" / f"logo{source.suffix.lower()}"
    target.parent.mkdir(exist_ok=True)
    while old := path():
        old.unlink()
    target.write_bytes(data)
    return target


def load() -> Logo:
    found = path()
    if not found:
        raise FarmError("There is no logo yet. Add one: farm label logo PICTURE.jpg")
    return read(found)


def read(source: Path) -> Logo:
    try:
        data = source.read_bytes()
    except OSError as error:
        raise FarmError(f"Could not open {source}: {error}") from error
    try:
        if data.startswith(b"\xff\xd8"):
            return _jpg(data)
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return _png(data)
    except (struct.error, IndexError):
        raise FarmError(f"{source} is damaged. Save the picture again") from None
    raise _unusable(source.name, "isn't a JPG or PNG")


def _unusable(name: str, why: str) -> FarmError:
    return FarmError(f"{name} {why}. Save it as a JPG with a white background, then try again")


def _jpg(data: bytes) -> Logo:
    at = 2
    while True:
        kind, size = struct.unpack(">xBH", data[at : at + 4])
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            break
        at += 2 + size
    bits, height, width, colors = struct.unpack(">BHHB", data[at + 4 : at + 10])
    space = {1: "/DeviceGray", 3: "/DeviceRGB"}.get(colors)
    if not space or bits != 8:
        raise _unusable("This JPG", "uses print colors that labels can't show")
    return Logo(width, height, f"/ColorSpace {space} /BitsPerComponent 8 /Filter /DCTDecode", data)


def _png(data: bytes) -> Logo:
    width, height, bits, kind, interlaced = struct.unpack(">IIBBxxB", data[16:29])
    chunks: dict[bytes, bytes] = {}
    at = 8
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at : at + 8])
        chunks[name] = chunks.get(name, b"") + data[at + 8 : at + 8 + size]
        at += size + 12
    if kind in (4, 6) or b"tRNS" in chunks:
        raise _unusable("This PNG", "has a see-through background")
    if interlaced or bits == 16:
        raise _unusable("This PNG", "is a kind that labels can't use")
    space = {0: "/DeviceGray", 2: "/DeviceRGB"}.get(kind)
    if not space:
        palette = chunks.get(b"PLTE", b"\0\0\0")
        space = f"[/Indexed /DeviceRGB {len(palette) // 3 - 1} <{palette.hex()}>]"
    return Logo(
        width,
        height,
        f"/ColorSpace {space} /BitsPerComponent {bits} /Filter /FlateDecode /DecodeParms"
        f" << /Predictor 15 /Colors {3 if kind == 2 else 1} /BitsPerComponent {bits}"
        f" /Columns {width} >>",
        chunks.get(b"IDAT", b""),
    )
