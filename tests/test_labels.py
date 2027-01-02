"""Product labels are fitted to their size, saved as PDFs, and handed to the farm's own printer."""

import re
import struct
import zlib

import pytest

from homestead_finance import FarmError, db, labels


@pytest.fixture
def label(farm):
    def write(name, text):
        path = db.data_dir() / "labels" / f"{name}.txt"
        path.write_text(text, encoding="utf-8")
        return path

    return write


@pytest.fixture
def printer(farm):
    """A stand-in for the farm's own script. It writes down what it was asked to print."""

    def write(code="open(__file__ + '.log', 'w').write(' '.join(sys.argv[1:]))"):
        script = db.data_dir() / "skills" / "label-printer" / "print.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(f"import sys\n{code}\n", encoding="utf-8")
        return script

    return write


def printed(name):
    """Each line of text on the PDF, with its size and where it starts."""
    page = (db.data_dir() / "exports" / "labels" / f"{name}.pdf").read_bytes().decode("latin-1")
    found = re.findall(r"BT /(.) (\S+) Tf (\S+) (\S+) Td <(\w*)> Tj ET", page)
    return [
        (bytes.fromhex(text).decode("cp1252"), font, float(size), float(x), float(y))
        for font, size, x, y, text in found
    ]


def texts(name):
    return [line[0] for line in printed(name)]


def test_a_label_is_filled_in(farm, label):
    label("eggs", "size: 3 x 2\n\n# Farm Eggs\nOne dozen, {Size}\nPacked {date}\n"
          "Best by {date + 30}\n---\n~ {farm}\n")  # fmt: skip
    assert "eggs: 3 x 2 inches; needs size" in farm("label", "list")
    out = farm("label", "make", "EGGS", "--set", "size=large", "--date", "2025-12-15")
    assert str(db.data_dir() / "exports" / "labels" / "eggs.pdf") in out
    assert texts("eggs") == [
        "Farm Eggs", "One dozen, large", "Packed Dec 15, 2025", "Best by Jan 14, 2026", "Test Farm",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("size", "box"),
    [
        ("2-5/8 x 1", "189.00 72.00"),
        ("2 5/8 x 1", "189.00 72.00"),
        ("4x6 in", "288.00 432.00"),
        ("2.25 x 3/4", "162.00 54.00"),
        ("100 x 150 mm", "283.46 425.20"),
    ],
)
def test_the_page_is_the_size_of_the_label(farm, label, size, box):
    label("x", f"size: {size}\nEggs")
    farm("label", "make", "x")
    made = (db.data_dir() / "exports" / "labels" / "x.pdf").read_bytes()
    assert f"/MediaBox [0 0 {box}]".encode() in made


@pytest.mark.parametrize("size", ["2-5/8 x 1", "1 x 1", "4 x 6", "1 x 4"])
def test_everything_stays_on_the_label(farm, label, size):
    label("x", f"size: {size}\n# Goat Milk Soap\n## Lavender\n4 oz\n\n~ Olive oil, goat milk, lye")
    farm("label", "make", "x")
    page = labels.read("x")
    for text, font, across, x, y in printed("x"):
        wide = labels._width(text, font == "B") * across
        edge = labels.margin(page)
        assert edge >= 0.07 * min(page.width, page.height) - 0.01
        assert x >= edge - 0.1
        assert x + wide <= page.width - edge + 0.1
        assert edge * 0.9 <= y <= page.height - edge
    sizes = [size for _, _, size, _, _ in printed("x")]
    assert sizes == sorted(sizes, reverse=True)


def test_only_long_lines_wrap(farm, label):
    label("x", "size: 2-5/8 x 1\n# Eggs\nPacked {date}\n" + "~ Keep cold and cook well. " * 3)
    farm("label", "make", "x", "--date", "2025-12-15")
    lines = texts("x")
    assert lines[:2] == ["Eggs", "Packed Dec 15, 2025"]
    assert len(lines) > 3


def test_the_pdf_index_points_at_each_part(farm, label):
    label("x", "size: 2 x 1\nJalapeño – ½ lb (hot)")
    farm("label", "make", "x")
    assert texts("x") == ["Jalapeño – ½ lb (hot)"]
    made = (db.data_dir() / "exports" / "labels" / "x.pdf").read_bytes()
    for number, start in enumerate(re.findall(rb"(\d{10}) 00000 n ", made), start=1):
        assert made[int(start) :].startswith(b"%d 0 obj" % number)
    assert made[int(re.search(rb"startxref\n(\d+)", made)[1]) :].startswith(b"xref")


@pytest.mark.parametrize(
    ("text", "flags", "error"),
    [
        ("# Eggs", (), "Start"),
        ("size: big\nEggs", (), "size: 2-5/8 x 1"),
        ("", (), "size: 2-5/8 x 1"),
        ("size: 2 x 1/0\nEggs", (), "size: 2-5/8 x 1"),
        ("size: 40 x 60\nEggs", (), "can't be right"),
        ("size: 2 x 1\n\n---\n", (), "nothing to print"),
        ("size: 2 x 1\n{weight} {price}", ("--set", "price=5"), 'Add --set "weight=..."'),
        ("size: 2 x 1\nEggs", ("--set", "price=5"), "doesn't ask for price"),
        ("size: 2 x 1\n{price}", ("--set", "5"), "Write --set like"),
        ("size: 2 x 1\n{price+5}", ("--set", "price=5"), "Only a date"),
        ("size: 2 x 1\nEggs \U0001f95a", (), "can't print"),
        ("size: 1 x 0.5\n" + "Keep cold. " * 40, (), "too much on it"),
        ("size: 1 x 0.5\n" + "W" * 40, (), "too much on it"),
    ],
)
def test_mistakes_say_what_to_fix(farm, label, text, flags, error):
    label("x", text)
    farm("label", "make", "x", *flags, error=error)


def test_an_unknown_label_shows_how_to_make_one(farm, label):
    assert "No labels yet" in farm("label", "list")
    label("eggs", labels.EXAMPLE)
    message = farm("label", "make", "../eggs", error="You have: eggs")
    assert labels.EXAMPLE in message
    farm("label", "make", "eggs", "--set", "size=large")


def test_a_label_with_a_mistake_is_still_listed(farm, label):
    label("x", "Eggs")
    label("y", "size: 2 x 1\nEggs")
    out = farm("label", "list")
    assert "x: NOT READY: Start" in out
    assert "y: 2 x 1 inches\n" in out


def test_printing_uses_the_farms_own_script(farm, label, printer):
    label("eggs", "size: 2 x 1\nEggs")
    assert "No label printer is set up" in farm("label", "list")
    farm("label", "print", "eggs", error="No label printer is set up yet")
    script = printer()
    assert "No label printer" not in farm("label", "list")
    farm("label", "print", "eggs", "--copies", "12")
    page = db.data_dir() / "exports" / "labels" / "eggs.pdf"
    assert script.with_name("print.py.log").read_text() == f"{page} 12"
    farm("label", "print", "eggs", "--copies", "0", error="1 or more")


def test_a_printer_problem_is_not_called_printed(farm, label, printer):
    label("eggs", "size: 2 x 1\nEggs")
    printer("sys.exit('The printer is off')")
    farm("label", "print", "eggs", error="The labels did not print")


def test_a_pdf_that_cannot_be_saved(farm, label, monkeypatch):
    label("eggs", "size: 2 x 1\nEggs")
    (db.data_dir() / "exports" / "labels" / "eggs.pdf").mkdir(parents=True)
    farm("label", "make", "eggs", error="Could not save")


def test_labels_are_backed_up(farm, label, tmp_path):
    outside = tmp_path / "usb"
    outside.mkdir()
    label("eggs", labels.EXAMPLE)
    farm("config", "backup-dir", outside)
    assert (outside / "labels" / "eggs.txt").read_text(encoding="utf-8") == labels.EXAMPLE


def test_books_from_before_labels(farm):
    (db.data_dir() / "labels").rmdir()
    assert "No labels yet" in farm("label", "list")
    with pytest.raises(FarmError, match="There are none yet"):
        labels.read("eggs")


# --- the logo ---


def png(path, wide=40, high=20, kind=2, bits=8, extra=(), interlaced=0):
    """A plain grey picture."""
    parts = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    row = b"\0" + b"\x40" * (wide * parts * bits // 8)
    chunks = [
        (b"IHDR", struct.pack(">IIBBBBB", wide, high, bits, kind, 0, 0, interlaced)),
        *extra,
        (b"IDAT", zlib.compress(row * high)),
        (b"IEND", b""),
    ]
    data = b"".join(
        struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))
        for name, body in chunks
    )
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + data)
    return path


def jpg(path, wide=40, high=20, colors=3):
    """Only the parts of a JPG that say how big it is."""
    comment = b"\xff\xfe" + struct.pack(">H", 6) + b"note"
    frame = b"\xff\xc2" + struct.pack(">HBHHB", 8 + 3 * colors, 8, high, wide, colors)
    path.write_bytes(b"\xff\xd8" + comment + frame + b"\0" * 3 * colors + b"\xff\xd9")
    return path


def drawn_logo(name):
    """The logo's width, height and lower left corner on the PDF, in points."""
    page = (db.data_dir() / "exports" / "labels" / f"{name}.pdf").read_bytes()
    return [
        float(n) for n in re.search(rb"q (\S+) 0 0 (\S+) (\S+) (\S+) cm /L Do Q", page).groups()
    ]


@pytest.mark.parametrize("picture", [png, jpg])
def test_a_logo_goes_above_the_text(farm, label, tmp_path, picture):
    source = picture(tmp_path / f"My Logo.{picture.__name__}")
    label("x", "size: 4 x 6\n{logo}\n# Eggs\nOne dozen")
    farm("label", "make", "x", error="There is no logo yet")
    assert "x: NOT READY: There is no logo" in farm("label", "list")
    farm("label", "logo", source)
    farm("label", "make", "x")
    wide, high, x, y = drawn_logo("x")
    assert wide / high == pytest.approx(2, abs=0.01)
    assert x + wide / 2 == pytest.approx(4 * 72 / 2, abs=0.1)
    assert texts("x") == ["Eggs", "One dozen"]
    assert all(y > line[4] + line[2] * 0.7 for line in printed("x"))
    made = (db.data_dir() / "exports" / "labels" / "x.pdf").read_bytes()
    assert b"/Width 40 /Height 20" in made
    assert made[int(re.search(rb"startxref\n(\d+)", made)[1]) :].startswith(b"xref")


def test_how_tall_the_logo_is(farm, label, tmp_path):
    farm("label", "logo", png(tmp_path / "a.png", wide=20, high=20))
    heights = []
    for share in ("{logo 20%}", "{logo}", "{ Logo 60 % }", "{logo 100%}", "{logo 300%}"):
        label("x", f"size: 4 x 6\n{share}\n" + "Eggs" * ("100" not in share and "300" not in share))
        farm("label", "make", "x")
        heights.append(drawn_logo("x")[1])
    edge = 0.07 * 4 * 72
    room = 6 * 72 - 2 * edge
    assert heights[:2] == pytest.approx([room * 0.2, room * 0.4], abs=0.1)
    # A square logo can't be taller than the label is wide.
    across = 4 * 72 - 2 * edge
    assert heights[2:] == pytest.approx([min(room * 0.6, across), across, across], abs=0.1)


def test_a_new_logo_replaces_the_old_one(farm, tmp_path):
    outside = tmp_path / "usb"
    outside.mkdir()
    farm("config", "backup-dir", outside)
    farm("label", "logo", png(tmp_path / "a.png"))
    farm("label", "logo", jpg(tmp_path / "b.jpg"))
    folder = db.data_dir() / "labels"
    assert [p.name for p in folder.iterdir()] == ["logo.jpg"]
    assert (outside / "labels" / "logo.jpg").exists()
    farm("label", "logo", folder / "logo.jpg")
    assert (folder / "logo.jpg").read_bytes() == (tmp_path / "b.jpg").read_bytes()


def test_pictures_that_cannot_be_used_say_what_to_do(farm, label, tmp_path):
    farm("label", "logo", png(tmp_path / "good.png"))
    clear = [(b"tRNS", b"\0\0\0\0\0\0")]
    (tmp_path / "x.svg").write_text("<svg/>")
    (tmp_path / "cut.jpg").write_bytes(b"\xff\xd8\xff")
    for source, error in (
        (png(tmp_path / "a.png", kind=6), "see-through background. Save it as a JPG"),
        (png(tmp_path / "b.png", extra=clear), "see-through background"),
        (png(tmp_path / "c.png", interlaced=1), "labels can't use"),
        (png(tmp_path / "d.png", bits=16), "labels can't use"),
        (jpg(tmp_path / "e.jpg", colors=4), "print colors"),
        (tmp_path / "x.svg", "isn't a JPG or PNG"),
        (tmp_path / "cut.jpg", "is damaged"),
        (tmp_path / "missing.png", "Could not open"),
    ):
        farm("label", "logo", source, error=error)
    assert [p.name for p in (db.data_dir() / "labels").iterdir()] == ["logo.png"]
    label("x", "size: 2 x 1\nOur {logo}")
    farm("label", "make", "x", error="on a line of its own")


def test_a_png_with_a_color_table(farm, label, tmp_path):
    table = [(b"PLTE", b"\0\0\0\xff\xff\xff")]
    farm("label", "logo", png(tmp_path / "a.png", kind=3, bits=1, extra=table))
    label("x", "size: 2 x 1\n{logo}")
    farm("label", "make", "x")
    made = (db.data_dir() / "exports" / "labels" / "x.pdf").read_bytes()
    assert b"[/Indexed /DeviceRGB 1 <000000ffffff>]" in made
