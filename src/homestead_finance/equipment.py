"""Equipment: what the farm owns, what was paid for it, and when it left."""

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date

from . import FarmError, db
from .books import add_center, find, parse_date
from .money import dollars, parse_cents

DEPARTURES = ("sold", "traded", "scrapped", "lost", "stolen", "given-away")


def _acquired(text: str) -> str:
    """A day, a month or just a year. Few people know the exact day they bought an old tractor."""
    text = text.strip().lower()
    if text in ("today", "yesterday"):
        return parse_date(text)
    problem = FarmError(f"'{text}' is not a date. Write 2019, 2019-04 or 2019-04-30")
    if not re.fullmatch(r"\d{4}(-\d{2}){0,2}", text, re.ASCII):
        raise problem
    try:
        date.fromisoformat(text + "-01-01"[len(text) - 4 :])
    except ValueError:
        raise problem from None
    if text < "1900":
        raise FarmError(f"{text} is too long ago. Is the year right?")
    if text > date.today().isoformat()[: len(text)]:
        raise FarmError(f"{text} is in the future. Add equipment once you have it")
    return text


def _model_year(text: str) -> int:
    if not re.fullmatch(r"\d{4}", text.strip(), re.ASCII):
        raise FarmError(f"'{text}' is not a model year. Write it like 1998")
    year = int(text)
    if not 1900 <= year <= date.today().year + 1:
        raise FarmError(f"{year} can't be the model year. Is it right?")
    return year


def _paid(text: str) -> int:
    cents = parse_cents(text)
    if cents < 0:
        raise FarmError("--paid can't be negative. Use 0 for something you were given")
    return cents


def _percent(text: str) -> int:
    match = re.fullmatch(r"(\d{1,3})\s*%?", text.strip(), re.ASCII)
    if not match or int(match[1]) > 100:
        raise FarmError(f"'{text}' is not a percent. Write the household's share like 30")
    return int(match[1])


# What can be known about an item: its option, its column, and how to read what was typed.
FACTS = {
    "make": ("make", str.strip),
    "model": ("model", str.strip),
    "model_year": ("model_year", _model_year),
    "serial": ("serial", str.strip),
    "acquired": ("acquired", _acquired),
    "paid": ("paid_cents", _paid),
    "household": ("household_pct", _percent),
}


def _columns(facts: dict[str, str | None], guess: bool) -> dict[str, object]:
    """Only what was given. An empty text clears a fact."""
    columns: dict[str, object] = {}
    for name, (column, read) in FACTS.items():
        text = facts.get(name)
        if text is not None:
            columns[column] = read(text) if text.strip() else None
    if guess or "paid_cents" in columns:
        columns["paid_guess"] = int(guess)
    return columns


def get(conn: sqlite3.Connection, name: str) -> sqlite3.Row:
    return find(conn, "v_equipment", name)


def _check(conn: sqlite3.Connection, item: int) -> None:
    row = conn.execute("SELECT * FROM v_equipment WHERE item = ?", (item,)).fetchone()
    if row["paid_guess"] and row["paid_cents"] is None:
        raise FarmError("--guess goes with a price: --paid 800 --guess")
    if row["out_date"] and row["acquired"] and row["out_date"] < row["acquired"]:
        raise FarmError(
            f"{row['name']} can't leave on {row['out_date']}, before you got it ({row['acquired']})"
        )


def _note_change(conn: sqlite3.Connection, name: str, what: str) -> None:
    conn.execute(
        "INSERT INTO audit (at, action) VALUES (?, ?)", (db.now(), f"equipment {name}: {what}")
    )


def _update(conn: sqlite3.Connection, item: int, columns: dict[str, object]) -> None:
    places = ", ".join(f"{c} = ?" for c in columns)
    conn.execute(f"UPDATE equipment SET {places} WHERE id = ?", (*columns.values(), item))


def add(
    conn: sqlite3.Connection,
    name: str,
    facts: dict[str, str | None],
    *,
    guess: bool = False,
    note: str | None = None,
) -> int:
    columns = _columns(facts, guess)
    with db.writing(conn):
        columns["center_id"] = add_center(conn, name, "other", note=note or None)
        columns["created_at"] = db.now()
        item = conn.execute(
            f"INSERT INTO equipment ({', '.join(columns)}) VALUES (?{', ?' * (len(columns) - 1)})",
            tuple(columns.values()),
        ).lastrowid
        _check(conn, item)
    return item


def edit(
    conn: sqlite3.Connection,
    name: str,
    facts: dict[str, str | None],
    *,
    guess: bool = False,
    note: str | None = None,
) -> None:
    """Fill in or correct facts. What they were before is kept in the audit table."""
    columns = _columns(facts, guess)
    if note is not None:
        columns["note"] = note.strip() or None
    if not columns:
        raise FarmError("Say what to change, for example: --serial 12345 or --paid 800")
    with db.writing(conn):
        old = get(conn, name)
        changes = [
            f"{c} {'(blank)' if old[c] is None else old[c]} -> {'(blank)' if v is None else v}"
            for c, v in columns.items()
            if old[c] != v
        ]
        if not changes:
            return
        if "note" in columns:
            conn.execute(
                "UPDATE centers SET note = ? WHERE name = ?", (columns.pop("note"), old["name"])
            )
        if columns:
            _update(conn, old["item"], columns)
        _check(conn, old["item"])
        _note_change(conn, old["name"], "; ".join(changes))


def out(conn: sqlite3.Connection, name: str, how: str, day: str, note: str) -> None:
    day = parse_date(day)
    with db.writing(conn):
        old = get(conn, name)
        if old["out_date"]:
            raise FarmError(
                f"{old['name']} already left ({old['out_how']}, {old['out_date']}). "
                f"If that was wrong: farm equipment back {old['name']}"
            )
        _update(conn, old["item"], {"out_date": day, "out_how": how, "out_note": note or None})
        _check(conn, old["item"])
        _note_change(conn, old["name"], f"{how} {day}")


def back(conn: sqlite3.Connection, name: str) -> None:
    with db.writing(conn):
        old = get(conn, name)
        if not old["out_date"]:
            raise FarmError(f"{old['name']} is still here")
        _update(conn, old["item"], {"out_date": None, "out_how": None, "out_note": None})
        _note_change(conn, old["name"], f"back; was {old['out_how']} {old['out_date']}")


def void(conn: sqlite3.Connection, item: int, reason: str) -> None:
    """Take off something that was entered by mistake. Its name can then be used again."""
    with db.writing(conn):
        row = conn.execute("SELECT * FROM v_equipment WHERE item = ?", (item,)).fetchone()
        if not row:
            raise FarmError(f"There is no E{item} to void")
        used = [
            f"{letter}{r[0]}"
            for letter, view, key in (("T", "v_money", "txn"), ("L", "v_logs", "log"))
            for r in conn.execute(
                f"SELECT DISTINCT {key} FROM {view} WHERE center = ? ORDER BY {key}", (row["name"],)
            )
        ]
        if used:
            raise FarmError(
                f"{row['name']} has records: {', '.join(used)}. Void or move those first, or use "
                f"'farm equipment out' if you no longer have it"
            )
        conn.execute(
            "UPDATE centers SET name = ? WHERE name = ?",
            (f"{row['name']} (voided E{item})", row["name"]),
        )
        _update(conn, item, {"voided_at": db.now(), "void_reason": reason})


@dataclass
class Item:
    """One piece of equipment, with what the books say about it."""

    row: sqlite3.Row
    acquired: str  # what they told us, or else the first purchase in the books
    bought: list[tuple[int, int]] = field(default_factory=list)  # entry, cents
    costs: int = 0
    sold: int = 0

    @property
    def status(self) -> str:
        return f"{self.row['out_how']} {self.row['out_date']}" if self.row["out_date"] else "here"

    @property
    def paid(self) -> str:
        """What they told us, then purchases in the books. Never added up: they may overlap."""
        parts = [f"{dollars(cents)} (T{txn})" for txn, cents in self.bought]
        if self.row["paid_cents"] is not None:
            about = "about " if self.row["paid_guess"] else ""
            parts.insert(0, about + dollars(self.row["paid_cents"]))
        return " + ".join(parts)


def items(conn: sqlite3.Connection, through: str = "9999") -> list[Item]:
    """The whole list, by name. Money is counted up to and including a date."""
    found = {
        r["name"]: Item(r, r["acquired"] or "")
        for r in conn.execute("SELECT * FROM v_equipment ORDER BY name")
    }
    for line in conn.execute(
        "SELECT center, txn, date, category_kind, SUM(amount_cents) AS cents FROM v_money"
        " WHERE center IN (SELECT name FROM v_equipment)"
        " GROUP BY center, txn, category_kind ORDER BY date, txn"
    ):
        item = found[line["center"]]
        if line["category_kind"] == "asset":
            item.acquired = item.acquired or line["date"]
        if line["date"] > through:
            continue
        if line["category_kind"] == "asset":
            item.bought.append((line["txn"], line["cents"]))
        elif line["category_kind"] == "expense":
            item.costs += line["cents"]
        elif line["category_kind"] == "form4797":
            item.sold += line["cents"]
    return list(found.values())


def owned_in(conn: sqlite3.Connection, year: int) -> list[Item]:
    """What the farm had at any time in a year, for the accountant."""
    return [
        i
        for i in items(conn, f"{year}-12-31")
        if i.acquired[:4] <= str(year) <= (i.row["out_date"] or "9999")[:4]
    ]
