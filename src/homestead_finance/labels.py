"""Labels for what the farm sells. Each one is a text file in data/labels.

A label becomes a PDF page of exactly its size, so any printer can print it. Printing straight to
a label printer is up to the farm's own script, because every printer is different.
"""

import re
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

from . import FarmError, db, logo
from .books import parse_date

POINTS = 72  # PDF points in an inch
MARGIN = 0.07  # of the label's shorter side: printers can't print right up to the edge
LEAST_MARGIN = 0.07 * POINTS
SMALLEST = 5  # points; smaller than this is hard to read on a label printer
COMFORTABLE = 9  # a line that fits at this size stays in one piece; longer ones wrap
LEADING = 1.18  # line height, in type sizes
STEP = 0.85  # each style is at most this much of the next bigger one, so small print looks small
GAP = 0.45  # a blank line or a rule, in sizes of ordinary text

# How a line starts, how big it is next to ordinary text, and whether it is bold. Biggest first.
STYLES = {"# ": (2.0, True), "## ": (1.4, True), "": (1.0, False), "~ ": (0.8, False)}

EXAMPLE = """size: 2-5/8 x 1

# Farm Eggs
One dozen, {size}
Packed {date}
~ {farm}
"""


@dataclass
class Label:
    name: str
    width: float  # points
    height: float
    rows: list[tuple[str, str]]  # style and text, or else "gap", "rule" or "logo" and its height
    picture: logo.Logo | None = None

    @property
    def blanks(self) -> list[str]:
        """What has to be filled in each time, in order."""
        found = [m[1].lower() for _, text in self.rows for m in _BLANK.finditer(text)]
        return [b for b in dict.fromkeys(found) if b not in ("farm", "date")]


_BLANK = re.compile(r"\{\s*([a-z][a-z0-9 _-]*?)\s*(?:\+\s*(\d{1,4})\s*)?\}", re.I)
_LOGO = re.compile(r"\{\s*logo\s*(?:(\d{1,3})\s*%\s*)?\}", re.I)
LOGO_HEIGHT = "40"  # percent of the label, unless the label says another
_SIDE = r"(\d+(?:\.\d+)?|(?:\d+[- ])?\d+/[1-9]\d*)"
_SIZE = re.compile(rf"{_SIDE}\s*x\s*{_SIDE}\s*(mm|in|inch|inches)?", re.I)


def folder() -> Path:
    return db.data_dir() / "labels"


def printer() -> Path:
    """The farm's own script. It gets the PDF and how many copies to print."""
    return db.data_dir() / "skills" / "label-printer" / "print.py"


def names() -> list[str]:
    return sorted((p.stem for p in folder().glob("*.txt")), key=str.lower)


def read(name: str) -> Label:
    found = next((n for n in names() if n.lower() == name.strip().lower()), None)
    if not found:
        known = f"You have: {', '.join(names())}" if names() else "There are none yet"
        raise FarmError(
            f"There is no label called '{name}'. {known}. To make one, write "
            f"{folder() / 'NAME.txt'}, for example:\n\n{EXAMPLE}"
        )
    path = folder() / f"{found}.txt"
    first, *lines = path.read_text(encoding="utf-8-sig").strip().splitlines() or [""]
    key, _, value = first.partition(":")
    size = _SIZE.fullmatch(value.strip()) if key.strip().lower() == "size" else None
    if not size:
        raise FarmError(f"Start {path} with the label's width and height: size: 2-5/8 x 1")
    scale = POINTS / 25.4 if (size[3] or "").lower() == "mm" else POINTS
    width, height = (_inches(side) * scale for side in size.group(1, 2))
    if not all(0.4 * POINTS <= side <= 12 * POINTS for side in (width, height)):
        raise FarmError(f"{value.strip()} can't be right for a label. Fix the size in {path}")
    rows = [_row(line.strip()) for line in "\n".join(lines).strip().splitlines()]
    if not any(style in STYLES or style == "logo" for style, _ in rows):
        raise FarmError(f"{path} has a size, but nothing to print. Add some lines below it")
    label = Label(found, width, height, rows)
    if any("logo" in blank.split() for blank in label.blanks):
        raise FarmError(f"Write {{logo}} or {{logo 50%}} on a line of its own in {path}")
    if any(style == "logo" for style, _ in rows):
        label.picture = logo.load()
    return label


def _inches(side: str) -> float:
    return float(sum(Fraction(part) for part in re.split("[- ]", side)))


def _row(line: str) -> tuple[str, str]:
    if not line:
        return "gap", ""
    if re.fullmatch("-{3,}", line):
        return "rule", ""
    if match := _LOGO.fullmatch(line):
        return "logo", match[1] or LOGO_HEIGHT
    style = next((s for s in STYLES if s and line.startswith(s)), "")
    return style, line[len(style) :].strip()


def fill(label: Label, farm: str, day: str, values: dict[str, str]) -> Label:
    """Put in the farm's name, the date and whatever else this label asks for."""
    values = {k.strip().lower(): v.strip() for k, v in values.items()}
    if unknown := [k for k in values if k not in label.blanks]:
        asks = ", ".join(label.blanks) or "nothing"
        raise FarmError(f"{label.name} doesn't ask for {', '.join(unknown)}. It asks for: {asks}")
    if missing := [b for b in label.blanks if not values.get(b)]:
        sets = " ".join(f'--set "{b}=..."' for b in missing)
        raise FarmError(f"{label.name} also needs: {', '.join(missing)}. Add {sets}")
    start = date.fromisoformat(parse_date(day))

    def put(match: re.Match) -> str:
        what = match[1].lower()
        if what == "date":
            then = start + timedelta(days=int(match[2] or 0))
            return f"{then:%b} {then.day}, {then.year}"
        if match[2]:
            raise FarmError(f"Only a date can have days added. Fix {match[0]} in {label.name}")
        return farm if what == "farm" else values[what]

    rows = [(style, _BLANK.sub(put, text)) for style, text in label.rows]
    for _, text in rows:
        for letter in text:
            if not _width(letter, False):
                raise FarmError(f"Labels can't print '{letter}'. Take it out of: {text}")
    return replace(label, rows=rows)


# --- fitting the text ---------------------------------------------------------------------


def _wrapped(text: str, bold: bool, size: float, width: float) -> list[str]:
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and _width(longer, bold) * size > width:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def _sizes(label: Label, base: float) -> dict[str, float]:
    """The type size of each style: as big as its own lines allow, but under the next bigger one."""
    sizes, limit = {}, label.height
    for style, (scale, bold) in STYLES.items():
        size = min(base * scale, limit)
        for text in (text for s, text in label.rows if s == style and text):
            whole = _width(text, bold)
            if whole * COMFORTABLE * scale > _room(label)[0]:
                whole = max(_width(word, bold) for word in text.split())
            size = min(size, _room(label)[0] / whole)
        if any(s == style for s, _ in label.rows):
            sizes[style] = size
            limit = size * STEP
    return sizes


def margin(label: Label) -> float:
    return max(LEAST_MARGIN, MARGIN * min(label.width, label.height))


def _room(label: Label) -> tuple[float, float]:
    edge = margin(label)
    return label.width - 2 * edge, label.height - 2 * edge


def _logo_size(label: Label, percent: str) -> tuple[float, float]:
    across, down = _room(label)
    shape = label.picture.width / label.picture.height
    high = min(down * min(int(percent), 100) / 100, across / shape)
    return high * shape, high


def _placed(label: Label, base: float) -> tuple[list[tuple[str, str, float]], float, float]:
    """Every printed line with its style and size, the total height, and the smallest size."""
    sizes = _sizes(label, base)
    smallest = min(sizes.values(), default=SMALLEST)
    gap = GAP * sizes.get("", smallest)
    lines = []
    for style, text in label.rows:
        if style in STYLES:
            size = sizes[style]
            wrapped = _wrapped(text, STYLES[style][1], size, _room(label)[0] + 0.01)
            lines += [(style, line, size * LEADING) for line in wrapped]
        elif style == "logo":
            lines.append((style, text, _logo_size(label, text)[1]))
        else:
            lines.append((style, "", gap))
    return lines, sum(height for _, _, height in lines), smallest


def _fitted(label: Label) -> list[tuple[str, str, float]]:
    """The biggest type that still fits."""
    low, high = 0.0, label.height
    for _ in range(40):
        middle = (low + high) / 2
        if _placed(label, middle)[1] <= _room(label)[1]:
            low = middle
        else:
            high = middle
    lines, _, smallest = _placed(label, low)
    if smallest < SMALLEST:
        raise FarmError(
            f"{label.name} has too much on it to read at this size. Take something out, shorten "
            f"the longest lines, or use a bigger label"
        )
    return lines


# --- the PDF ------------------------------------------------------------------------------


def pdf(label: Label) -> bytes:
    """One page, the size of the label, in Helvetica, which every PDF program has built in."""
    lines = _fitted(label)
    top = (label.height + sum(height for _, _, height in lines)) / 2
    drawn = []
    for style, text, height in lines:
        if style == "rule":
            y = top - height / 2
            edge = margin(label)
            drawn.append(f"0.8 w {edge:.2f} {y:.2f} m {label.width - edge:.2f} {y:.2f} l S")
        elif style == "logo":
            wide, high = _logo_size(label, text)
            x = (label.width - wide) / 2
            drawn.append(f"q {wide:.2f} 0 0 {high:.2f} {x:.2f} {top - high:.2f} cm /L Do Q")
        elif text:
            bold, size = STYLES[style][1], height / LEADING
            x = (label.width - _width(text, bold) * size) / 2
            letters = text.encode("cp1252").hex()
            drawn.append(
                f"BT /{'B' if bold else 'R'} {size:.2f} Tf {x:.2f} {top - 0.9 * size:.2f} Td "
                f"<{letters}> Tj ET"
            )
        top -= height
    page = "\n".join(drawn)
    images = "/XObject << /L 7 0 R >> " if label.picture else ""
    font = "<< /Type /Font /Subtype /Type1 /Encoding /WinAnsiEncoding /BaseFont /{} >>"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None >> >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {label.width:.2f} {label.height:.2f}]"
        f" /Contents 4 0 R /Resources << {images}/Font << /R 5 0 R /B 6 0 R >> >> >>",
        f"<< /Length {len(page)} >>\nstream\n{page}\nendstream",
        font.format("Helvetica"),
        font.format("Helvetica-Bold"),
    ]
    bodies = [body.encode("ascii") for body in objects]
    if picture := label.picture:
        about = (
            f"<< /Type /XObject /Subtype /Image /Width {picture.width} /Height {picture.height}"
            f" {picture.about} /Length {len(picture.data)} >>\nstream\n"
        )
        bodies.append(about.encode("ascii") + picture.data + b"\nendstream")
    made, starts = b"%PDF-1.4\n", []
    for number, body in enumerate(bodies, start=1):
        starts.append(len(made))
        made += b"%d 0 obj\n%b\nendobj\n" % (number, body)
    table = "".join(f"{start:010d} 00000 n \n" for start in starts)
    end = (
        f"xref\n0 {len(starts) + 1}\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size {len(starts) + 1} /Root 1 0 R >>\nstartxref\n{len(made)}\n%%EOF\n"
    )
    return made + end.encode("ascii")


def make(conn: sqlite3.Connection, name: str, day: str, values: dict[str, str]) -> Path:
    label = fill(read(name), db.setting(conn, "name") or "", day, values)
    target = db.data_dir() / "exports" / "labels" / f"{label.name}.pdf"
    made = pdf(label)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(made)
    except OSError as error:
        raise FarmError(
            f"Could not save {target}. If it is open in another program, close it there: {error}"
        ) from error
    return target


def send(page: Path, copies: int) -> None:
    """Hand the label to the farm's own printer script."""
    if copies < 1:
        raise FarmError("--copies has to be 1 or more")
    if not printer().is_file():
        raise FarmError(
            f"No label printer is set up yet. The label is in {page}: open it and print it at "
            f"actual size, or ask Claude to set up your label printer"
        )
    sys.stdout.flush()
    done = subprocess.run([sys.executable, str(printer()), str(page), str(copies)])
    if done.returncode:
        raise FarmError(f"The labels did not print. The script is {printer()}")


# How wide each letter is, in thousandths of the type size, for cp1252 letters from 32 up.
# 0 means there is no such letter.
_REGULAR = """
    278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556
    556 556 556 556 278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667
    556 833 722 778 667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 333 556
    556 500 556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722
    500 500 500 334 260 334 584 750 556 0 222 556 333 1000 556 556 333 1000 667 333 1000 0
    611 0 0 222 222 333 333 350 556 1000 333 1000 500 333 944 0 500 667 278 333 556 556 556
    556 260 556 333 737 370 556 584 333 737 552 400 549 333 333 333 576 537 333 333 333 365
    556 834 834 834 611 667 667 667 667 667 667 1000 722 667 667 667 667 278 278 278 278 722
    722 778 778 778 778 778 584 778 722 722 722 722 667 667 611 556 556 556 556 556 556 889
    500 556 556 556 556 278 278 278 278 556 556 556 556 556 556 556 549 611 556 556 556 556
    500 556 500
"""
_BOLD = """
    278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556
    556 556 556 556 333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 556 722
    611 833 722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 556 333 556
    611 556 611 556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778
    556 556 500 389 280 389 584 750 556 0 278 556 500 1000 556 556 333 1000 667 333 1000 0
    611 0 0 278 278 500 500 350 556 1000 333 1000 556 333 944 0 500 667 278 333 556 556 556
    556 280 556 333 737 370 556 584 333 737 552 400 549 333 333 333 576 556 333 333 333 365
    556 834 834 834 611 722 722 722 722 722 722 1000 722 667 667 667 667 278 278 278 278 722
    722 778 778 778 778 778 584 778 722 722 722 722 667 667 611 556 556 556 556 556 556 889
    556 556 556 556 556 278 278 278 278 611 611 611 611 611 611 611 549 611 611 611 611 611
    556 611 556
"""
_WIDTHS = {False: _REGULAR.split(), True: _BOLD.split()}


def _width(text: str, bold: bool) -> float:
    """In type sizes. 0 if it has nothing that can be printed."""
    letters = text.encode("cp1252", errors="ignore")
    return sum(int(_WIDTHS[bold][letter - 32]) for letter in letters if letter >= 32) / 1000
