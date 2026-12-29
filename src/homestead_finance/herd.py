"""Animals and farm logs: head counts, named animals, eggs, milk, treatments, weights."""

import sqlite3

from . import FarmError, db
from .books import add_center, check_name, find, parse_date
from .money import parse_milli, split

ARRIVALS = ("start", "bought", "born", "hatched", "found")
DEPARTURES = ("sold", "died", "butchered", "predator", "lost", "given-away")

# Log kinds. Production is what cost-per-unit is worked out for. The value is the usual unit.
PRODUCTION = {"eggs": "egg", "milk": None, "meat": "lb", "honey": "lb", "fiber": "lb",
              "harvest": None, "made": None}  # fmt: skip
OTHER_LOGS = {"weight": "lb", "miles": "mile", "home-use": None, "treatment": None, "health": None,
              "breeding": None, "feeding": None, "note": None}  # fmt: skip
NEEDS_QUANTITY = {*PRODUCTION, "weight", "miles", "home-use"}


def _event(
    conn: sqlite3.Connection,
    batch: int | None,
    day: str,
    herd: int,
    animal: int | None,
    kind: str,
    change: int,
    note: str,
) -> int:
    batch = (
        batch or conn.execute("SELECT COALESCE(MAX(batch), 0) + 1 FROM herd_events").fetchone()[0]
    )
    conn.execute(
        "INSERT INTO herd_events (batch, date, herd_id, animal_id, kind, change, note, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (batch, day, herd, animal, kind, change, note, db.now()),
    )
    return batch


def _check_counts(conn: sqlite3.Connection, herd: int) -> None:
    """The head count, and each animal's place in the herd, must make sense on every date."""
    counts: dict[int | None, int] = {}
    for event in conn.execute(
        "SELECT * FROM herd_events WHERE herd_id = ? AND voided_at IS NULL"
        " ORDER BY date, change DESC, id",
        (herd,),
    ):
        who = event["animal_id"]
        counts[who] = counts.get(who, 0) + event["change"]
        if counts[who] < 0:
            name = "the unnamed animals" if who is None else _name(conn, who)
            raise FarmError(
                f"That doesn't fit: {name} in {_name(conn, herd)} would be below zero on "
                f"{event['date']}. Check the count, the date, or name the animal that left"
            )
        if who is not None and counts[who] > 1:
            raise FarmError(f"{_name(conn, who)} is already in {_name(conn, herd)}")


def _name(conn: sqlite3.Connection, center: int) -> str:
    return conn.execute("SELECT name FROM centers WHERE id = ?", (center,)).fetchone()[0]


def _typed(conn: sqlite3.Connection, name: str, type_: str) -> sqlite3.Row:
    row = find(conn, "centers", name)
    if row["type"] != type_:
        raise FarmError(f"'{row['name']}' is a {row['type']}, not a {type_}")
    return row


def headcount(conn: sqlite3.Connection, herd: int, day: str) -> int:
    return conn.execute(
        "SELECT COALESCE(SUM(change), 0) FROM herd_events"
        " WHERE herd_id = ? AND date <= ? AND voided_at IS NULL",
        (herd, day),
    ).fetchone()[0]


def members(conn: sqlite3.Connection, herd: int, day: str) -> list[int]:
    """The named animals in a herd on a date."""
    rows = conn.execute(
        "SELECT animal_id FROM herd_events WHERE herd_id = ? AND date <= ? AND voided_at IS NULL"
        " AND animal_id IS NOT NULL GROUP BY animal_id HAVING SUM(change) > 0 ORDER BY animal_id",
        (herd, day),
    )
    return [r[0] for r in rows]


def add_herd(conn: sqlite3.Connection, name: str, species: str, count: int, day: str) -> None:
    day = parse_date(day)
    if count < 0:
        raise FarmError("A head count can't be negative")
    with db.writing(conn):
        herd = add_center(conn, name, "herd", species=species)
        if count:
            _event(conn, None, day, herd, None, "start", count, "")


def change(
    conn: sqlite3.Connection, name: str, number: int, how: str, day: str, note: str
) -> tuple[str, int]:
    """Unnamed animals arrive or leave. Returns the herd's name and its count on that date."""
    day = parse_date(day)
    if number == 0:
        raise FarmError("Say how many arrived (+12) or left (-2)")
    if how != "recount" and how not in (ARRIVALS if number > 0 else DEPARTURES):
        options = ARRIVALS if number > 0 else DEPARTURES
        raise FarmError(f"For {number:+d}, --how is one of: {', '.join(options)}, recount")
    with db.writing(conn):
        herd = _typed(conn, name, "herd")
        _event(conn, None, day, herd["id"], None, how, number, note)
        _check_counts(conn, herd["id"])
    return herd["name"], headcount(conn, herd["id"], day)


def add_animal(
    conn: sqlite3.Connection,
    name: str,
    herd_name: str,
    how: str,
    day: str,
    *,
    already_counted: bool = False,
    note: str = "",
    **facts: str | None,
) -> None:
    day = parse_date(day)
    if facts.get("born"):
        facts["born"] = parse_date(facts["born"])
    if how in ("born", "hatched"):
        facts["born"] = facts.get("born") or day
    facts["origin"] = facts.get("origin") or ("purchased" if how == "bought" else "raised")
    facts["purpose"] = facts.get("purpose") or "other"
    with db.writing(conn):
        herd = _typed(conn, herd_name, "herd")
        animal = add_center(
            conn, name, "animal", parent_id=herd["id"], species=herd["species"], note=note or None
        )
        columns = ("tag", "breed", "sex", "born", "dam", "sire", "origin", "purpose")
        conn.execute(
            f"INSERT INTO animals (center_id, {', '.join(columns)})"
            f" VALUES (?{', ?' * len(columns)})",
            (animal, *(facts.get(c) for c in columns)),
        )
        batch = _event(conn, None, day, herd["id"], animal, how, 1, note)
        if already_counted:
            _event(conn, batch, day, herd["id"], None, "named", -1, check_name(name))
        _check_counts(conn, herd["id"])


def animal_out(conn: sqlite3.Connection, name: str, how: str, day: str, note: str) -> None:
    day = parse_date(day)
    with db.writing(conn):
        animal = _typed(conn, name, "animal")
        _event(conn, None, day, animal["parent_id"], animal["id"], how, -1, note)
        _check_counts(conn, animal["parent_id"])


def animal_move(conn: sqlite3.Connection, name: str, herd_name: str, day: str) -> None:
    day = parse_date(day)
    with db.writing(conn):
        animal, herd = _typed(conn, name, "animal"), _typed(conn, herd_name, "herd")
        old = animal["parent_id"]
        if old == herd["id"]:
            raise FarmError(f"{animal['name']} is already in {herd['name']}")
        batch = _event(conn, None, day, old, animal["id"], "moved-out", -1, "")
        _event(conn, batch, day, herd["id"], animal["id"], "moved-in", 1, "")
        conn.execute("UPDATE centers SET parent_id = ? WHERE id = ?", (herd["id"], animal["id"]))
        _check_counts(conn, old)
        _check_counts(conn, herd["id"])


def void_event(conn: sqlite3.Connection, event: int, reason: str) -> int:
    """Undo a herd change, along with anything recorded as part of the same step."""
    with db.writing(conn):
        row = conn.execute("SELECT * FROM herd_events WHERE id = ?", (event,)).fetchone()
        if not row or row["voided_at"]:
            raise FarmError(f"There is no H{event} to void")
        undone = conn.execute(
            "SELECT * FROM herd_events WHERE batch = ?", (row["batch"],)
        ).fetchall()
        conn.execute(
            "UPDATE herd_events SET voided_at = ?, void_reason = ? WHERE batch = ?",
            (db.now(), reason, row["batch"]),
        )
        for animal in {e["animal_id"] for e in undone if e["animal_id"]}:
            latest = conn.execute(
                "SELECT herd_id FROM herd_events WHERE animal_id = ? AND change > 0"
                " AND voided_at IS NULL ORDER BY date DESC, id DESC LIMIT 1",
                (animal,),
            ).fetchone()
            if latest:
                conn.execute("UPDATE centers SET parent_id = ? WHERE id = ?", (latest[0], animal))
        for herd in {e["herd_id"] for e in undone}:
            _check_counts(conn, herd)
    return len(undone)


def status(conn: sqlite3.Connection, animal: int) -> str:
    row = conn.execute(
        "SELECT kind, change FROM herd_events WHERE animal_id = ? AND voided_at IS NULL"
        " ORDER BY date DESC, id DESC LIMIT 1",
        (animal,),
    ).fetchone()
    if not row:
        return "removed"
    return "here" if row["change"] > 0 else row["kind"]


def log(
    conn: sqlite3.Connection,
    center_name: str,
    kind: str,
    amount: str | None,
    unit: str | None,
    day: str,
    note: str,
    holds: dict[str, str | None],
) -> tuple[int, sqlite3.Row]:
    day = parse_date(day)
    dates = {k: parse_date(v, future=True) if v else None for k, v in holds.items()}
    if any(d and d < day for d in dates.values()):
        raise FarmError("A withdrawal date can't be before the treatment")
    milli = parse_milli(amount) if amount else None
    if kind in NEEDS_QUANTITY and not milli:
        raise FarmError(f"How much? Example: farm log {center_name} {kind} 12")
    with db.writing(conn):
        center = find(conn, "centers", center_name)
        if milli:
            milli, unit = _unit(conn, center, kind, milli, unit)
        row = conn.execute(
            "INSERT INTO logs (date, center_id, kind, qty_milli, unit, note, hold_meat, hold_milk,"
            " hold_eggs, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (day, center["id"], kind, milli, unit, note,
             dates.get("meat"), dates.get("milk"), dates.get("eggs"), db.now()),
        ).lastrowid  # fmt: skip
    return row, conn.execute("SELECT * FROM logs WHERE id = ?", (row,)).fetchone()


def _unit(
    conn: sqlite3.Connection, center: sqlite3.Row, kind: str, milli: int, unit: str | None
) -> tuple[int, str]:
    """Keep one unit per product per herd or crop, so totals never mix pounds and gallons."""
    unit = unit.strip().lower() if unit else None
    if kind == "eggs":
        if unit in ("dozen", "doz"):
            milli, unit = milli * 12, "egg"
        elif unit in (None, "eggs", "each"):
            unit = "egg"
        if milli % 1000:
            raise FarmError("Eggs are counted whole")
    used = conn.execute(
        "SELECT g.unit FROM logs g JOIN centers n ON n.id = g.center_id"
        " WHERE COALESCE(n.parent_id, n.id) = ? AND g.kind = ? AND g.unit IS NOT NULL"
        " AND g.voided_at IS NULL ORDER BY g.id DESC LIMIT 1",
        (center["parent_id"] or center["id"], kind),
    ).fetchone()
    # Home use covers different products, so its units may differ.
    if used and kind != "home-use":
        if unit and unit != used[0]:
            raise FarmError(f"{center['name']} {kind} is kept in '{used[0]}', not '{unit}'")
        return milli, used[0]
    unit = unit or {**PRODUCTION, **OTHER_LOGS}.get(kind)
    if not unit:
        raise FarmError(f"Which unit? Example: --unit lb (it is remembered for {kind})")
    return milli, unit


def void_log(conn: sqlite3.Connection, entry: int, reason: str) -> None:
    with db.writing(conn):
        done = conn.execute(
            "UPDATE logs SET voided_at = ?, void_reason = ? WHERE id = ? AND voided_at IS NULL",
            (db.now(), reason, entry),
        )
        if not done.rowcount:
            raise FarmError(f"There is no L{entry} to void")


def shares_of_herd_line(
    conn: sqlite3.Connection, herd: int, day: str, cents: int
) -> dict[int, int]:
    """Each named animal's even share of a herd cost on the day it was paid."""
    heads, named = headcount(conn, herd, day), members(conn, herd, day)
    if not named:
        return {}
    return dict(zip(named, split(cents, [1] * heads), strict=False))
