"""Money in and out: transactions, splits, receipts, corrections and year locks."""

import difflib
import hashlib
import re
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from . import FarmError, db, tax
from .money import dollars, parse_cents, split

RECEIPT_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf", ".heic", ".txt", ".html"}
_SHARE = re.compile(r"^(.*\S)\s+(\d+(?:\.\d+)?)\s*%$")


def parse_date(text: str, *, future: bool = False) -> str:
    word = text.strip().lower()
    if word in ("today", "yesterday"):
        return (date.today() - timedelta(days=word == "yesterday")).isoformat()
    try:
        day = date.fromisoformat(word)
    except ValueError:
        raise FarmError(f"'{text}' is not a date. Write it like 2026-03-31") from None
    if day.year < 2000:
        raise FarmError(f"{day} is too long ago. Is the year right?")
    if day > date.today() and not future:
        raise FarmError(f"{day} is in the future. Record things on the day they happen")
    return day.isoformat()


def find(conn: sqlite3.Connection, table: str, name: str) -> sqlite3.Row:
    """Look up a name exactly (ignoring case). Never guesses; suggests close names instead."""
    row = conn.execute(f"SELECT * FROM {table} WHERE name = ?", (name.strip(),)).fetchone()
    if row:
        return row
    names = [r[0] for r in conn.execute(f"SELECT name FROM {table} ORDER BY name")]
    lowered = {n.lower(): n for n in names}
    close = [lowered[n] for n in difflib.get_close_matches(name.strip().lower(), lowered, 4, 0.5)]
    close += [n for n in names if name.strip().lower() in n.lower() and n not in close]
    what = {"accounts": "account", "categories": "category", "centers": "herd, crop or center",
            "v_equipment": "equipment"}  # fmt: skip
    hint = f" Close matches: {', '.join(close)}." if close else ""
    raise FarmError(f"There is no {what[table]} called '{name.strip()}'.{hint}")


def check_name(name: str) -> str:
    name = " ".join(name.split())
    if not name or re.search(r"[;,%]", name):
        raise FarmError("Names can't be empty or contain a comma, semicolon or % sign")
    return name


def add_center(
    conn: sqlite3.Connection,
    name: str,
    type_: str,
    *,
    parent_id: int | None = None,
    species: str | None = None,
    note: str | None = None,
) -> int:
    name = check_name(name)
    if conn.execute("SELECT 1 FROM centers WHERE name = ?", (name,)).fetchone():
        raise FarmError(f"'{name}' already exists. Pick a different name, such as '{name} 2'")
    return conn.execute(
        "INSERT INTO centers (name, type, parent_id, species, note) VALUES (?, ?, ?, ?, ?)",
        (name, type_, parent_id, species, note),
    ).lastrowid


def add_account(
    conn: sqlite3.Connection, name: str, kind: str, opening: str = "0", as_of: str | None = None
) -> None:
    name, cents = check_name(name), parse_cents(opening)
    if cents and not as_of:
        raise FarmError("An opening balance needs a date: --as-of 2026-01-01")
    if conn.execute("SELECT 1 FROM accounts WHERE name = ?", (name,)).fetchone():
        raise FarmError(f"There is already an account called '{name}'")
    conn.execute(
        "INSERT INTO accounts (name, kind, opening_cents, opening_date) VALUES (?, ?, ?, ?)",
        (name, kind, cents, parse_date(as_of) if as_of else None),
    )


def add_category(conn: sqlite3.Connection, name: str, like: str, about: str) -> None:
    name, model = check_name(name), find(conn, "categories", like)
    if conn.execute("SELECT 1 FROM categories WHERE name = ?", (name,)).fetchone():
        raise FarmError(f"There is already a category called '{name}'")
    conn.execute(
        "INSERT INTO categories (name, kind, tax_key, about) VALUES (?, ?, ?, ?)",
        (name, model["kind"], model["tax_key"], about or f"Like {model['name']}"),
    )


@dataclass
class Line:
    amount: int
    category: sqlite3.Row
    shares: list[tuple[int, Decimal]]  # center id, weight
    note: str
    basis: int | None


def parse_line(conn: sqlite3.Connection, text: str, kind: str) -> Line:
    """'AMOUNT; CATEGORY; WHO IT IS FOR; NOTE', plus 'basis=AMOUNT' when selling resale stock."""
    parts = [p.strip() for p in text.split(";")]
    if len(parts) < 3 or not all(parts[:3]):
        raise FarmError(f"'{text}' should look like: 42.25; feed; chickens; layer pellets")
    category = find(conn, "categories", parts[1])
    if category["kind"] not in (tax.INCOME_KINDS if kind == "income" else tax.EXPENSE_KINDS):
        verb = "a sale" if kind == "income" else "a purchase"
        raise FarmError(f"'{category['name']}' can't be used on {verb}. See: farm category list")
    basis, notes = None, []
    for extra in parts[3:]:
        if extra.lower().startswith("basis="):
            basis = parse_cents(extra[6:])
        elif extra:
            notes.append(extra)
    if category["tax_key"] == "1a" and basis is None:
        raise FarmError(
            f"'{category['name']}' needs what you paid for what was sold: add '; basis=120.00'"
        )
    if basis is not None and category["tax_key"] not in ("1a", "4797"):
        raise FarmError("basis= only goes with resale, breeding stock or equipment sales")
    if basis is not None and basis < 0:
        raise FarmError("basis= can't be negative")
    return Line(parse_cents(parts[0]), category, _shares(conn, parts[2]), "; ".join(notes), basis)


def _shares(conn: sqlite3.Connection, text: str) -> list[tuple[int, Decimal]]:
    names = [n.strip() for n in text.split(",") if n.strip()]
    matches = [_SHARE.match(n) for n in names]
    if any(matches):
        if not all(matches):
            raise FarmError(f"'{text}': give every name a percent, or none for an even split")
        shares = [(find(conn, "centers", m[1])["id"], Decimal(m[2])) for m in matches]
        if sum(w for _, w in shares) != 100:
            raise FarmError(f"'{text}': the percents add up to {sum(w for _, w in shares)}")
        if any(w == 0 for _, w in shares):
            raise FarmError(f"'{text}': leave out anything with 0%")
    else:
        shares = [(find(conn, "centers", n)["id"], Decimal(1)) for n in names]
    if len({i for i, _ in shares}) != len(shares):
        raise FarmError(f"'{text}': the same name is there twice")
    return shares


def check_unlocked(conn: sqlite3.Connection, day: str) -> None:
    if conn.execute("SELECT 1 FROM locks WHERE year = ?", (int(day[:4]),)).fetchone():
        raise FarmError(
            f"{day[:4]} is locked because its year-end pack is final. "
            f"To change it: farm unlock {day[:4]} --reason WHY"
        )


@dataclass
class Entry:
    kind: str  # expense, income or transfer
    date: str
    party: str
    account: str
    total: str
    lines: list[str]
    to_account: str | None = None
    memo: str = ""
    spread: str | None = None
    receipts: list[str] | None = None
    replaces: int | None = None
    allow_duplicate: bool = False


def record(conn: sqlite3.Connection, entry: Entry) -> int:
    """Save one transaction. Either everything below is right and saved, or nothing changes."""
    day, total = parse_date(entry.date), parse_cents(entry.total)
    party = " ".join(entry.party.split())
    if not party:
        raise FarmError("Say who it was paid to or who bought it")
    if total == 0:
        raise FarmError("The total can't be zero")
    files = [_receipt_file(conn, r) for r in entry.receipts or []]
    if len({digest for _, digest in files}) != len(files):
        raise FarmError("The same receipt file is listed twice")
    copied: list[Path | None] = []
    try:
        with db.writing(conn):
            check_unlocked(conn, day)
            old = None
            if entry.replaces is not None:
                old = _live(conn, entry.replaces)
                _void(conn, old, f"Replaced: {entry.memo or 'corrected'}")
            known = conn.execute(
                "SELECT party FROM transactions WHERE party = ? COLLATE NOCASE LIMIT 1", (party,)
            ).fetchone()
            party = known[0] if known else party
            twin = conn.execute(
                "SELECT id FROM transactions WHERE voided_at IS NULL AND kind = ? AND date = ?"
                " AND total_cents = ? AND party = ?",
                (entry.kind, day, total, party),
            ).fetchone()
            if twin and not entry.allow_duplicate:
                raise FarmError(
                    f"This looks like T{twin[0]}: same day, amount and name. "
                    "If it really happened twice, add --allow-duplicate"
                )
            account = find(conn, "accounts", entry.account)
            target = find(conn, "accounts", entry.to_account) if entry.to_account else None
            if entry.kind == "transfer" and (total < 0 or account["id"] == target["id"]):
                raise FarmError("A transfer moves a positive amount between two accounts")
            txn = conn.execute(
                "INSERT INTO transactions (date, kind, party, account_id, to_account_id,"
                " total_cents, memo, replaces_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (day, entry.kind, party, account["id"], target and target["id"], total,
                 entry.memo, entry.replaces, db.now()),
            ).lastrowid  # fmt: skip
            if entry.kind != "transfer":
                _save_lines(conn, txn, entry, total)
            if old:
                conn.execute("UPDATE receipts SET txn_id = ? WHERE txn_id = ?", (txn, old["id"]))
            for source, digest in files:
                copied.append(_store_receipt(conn, txn, day, party, source, digest))
    except BaseException:
        for path in filter(None, copied):
            path.unlink(missing_ok=True)
        raise
    inbox = db.data_dir() / "inbox"
    for source, _ in files:
        if source.is_relative_to(inbox):
            source.unlink()
    return txn


def _save_lines(conn: sqlite3.Connection, txn: int, entry: Entry, total: int) -> None:
    lines = [parse_line(conn, text, entry.kind) for text in entry.lines]
    if not lines:
        raise FarmError("Say what it was for with at least one --line")
    if any(line.amount == 0 for line in lines):
        raise FarmError("A line can't be zero")
    if entry.spread:
        extra = parse_cents(entry.spread)
        if any(line.amount < 0 for line in lines):
            raise FarmError("--spread only works when every line is positive")
        for line, part in zip(lines, split(extra, [n.amount for n in lines]), strict=True):
            line.amount += part
    added = sum(line.amount for line in lines)
    if added != total:
        raise FarmError(
            f"The lines add up to {dollars(added)} but the total is {dollars(total)} "
            f"(off by {dollars(total - added)}). Tax, shipping or a discount goes in --spread"
        )
    for line in lines:
        weights = [w for _, w in line.shares]
        amounts = split(line.amount, weights)
        bases = split(line.basis, weights) if line.basis is not None else [None] * len(weights)
        for (center, _), amount, basis in zip(line.shares, amounts, bases, strict=True):
            conn.execute(
                "INSERT INTO lines (txn_id, category_id, center_id, amount_cents, basis_cents,"
                " note) VALUES (?, ?, ?, ?, ?, ?)",
                (txn, line.category["id"], center, amount, basis, line.note),
            )


def _receipt_file(conn: sqlite3.Connection, name: str) -> tuple[Path, str]:
    path = Path(name).expanduser()
    if not path.is_file():
        path = db.data_dir() / "inbox" / name
    if not path.is_file():
        raise FarmError(f"There is no receipt file at {name}")
    if path.suffix.lower() not in RECEIPT_TYPES:
        raise FarmError(f"{path.name} is not a photo or PDF")
    path = path.resolve()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    used = conn.execute(
        "SELECT txn_id, voided_at FROM receipts r JOIN transactions t ON t.id = r.txn_id"
        " WHERE sha256 = ?",
        (digest,),
    ).fetchone()
    if used and not used["voided_at"]:
        raise FarmError(f"{path.name} is already the receipt for T{used['txn_id']}")
    return path, digest


def _store_receipt(
    conn: sqlite3.Connection, txn: int, day: str, party: str, source: Path, digest: str
) -> Path | None:
    """File a receipt. Returns the new file, or None if it came over from a voided entry."""
    if conn.execute("UPDATE receipts SET txn_id = ? WHERE sha256 = ?", (txn, digest)).rowcount:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", party.lower()).strip("-")[:40] or "receipt"
    folder = db.data_dir() / "receipts" / day[:4]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{day}-T{txn}-{slug}-{digest[:6]}{source.suffix.lower()}"
    conn.execute(
        "INSERT INTO receipts (txn_id, path, sha256, added_at) VALUES (?, ?, ?, ?)",
        (txn, target.relative_to(db.data_dir()).as_posix(), digest, db.now()),
    )
    shutil.copy2(source, target)
    return target


def attach(conn: sqlite3.Connection, txn: int, name: str) -> None:
    """Add a receipt to something already recorded."""
    row = _live(conn, txn)
    source, digest = _receipt_file(conn, name)
    with db.writing(conn):
        _store_receipt(conn, txn, row["date"], row["party"], source, digest)
    if source.is_relative_to(db.data_dir() / "inbox"):
        source.unlink()


def inbox() -> list[Path]:
    folder = db.data_dir() / "inbox"
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith("."))


def _live(conn: sqlite3.Connection, txn: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM transactions WHERE id = ?", (txn,)).fetchone()
    if not row:
        raise FarmError(f"There is no T{txn}")
    if row["voided_at"]:
        raise FarmError(f"T{txn} is already voided ({row['void_reason']})")
    return row


def _void(conn: sqlite3.Connection, row: sqlite3.Row, reason: str) -> None:
    check_unlocked(conn, row["date"])
    conn.execute(
        "UPDATE transactions SET voided_at = ?, void_reason = ? WHERE id = ?",
        (db.now(), reason, row["id"]),
    )


def void(conn: sqlite3.Connection, txn: int, reason: str) -> None:
    with db.writing(conn):
        _void(conn, _live(conn, txn), reason)


def lock(conn: sqlite3.Connection, year: int) -> None:
    with db.writing(conn):
        conn.execute("INSERT OR IGNORE INTO locks VALUES (?, ?)", (year, db.now()))
        conn.execute("INSERT INTO audit (at, action) VALUES (?, ?)", (db.now(), f"lock {year}"))


def unlock(conn: sqlite3.Connection, year: int, reason: str) -> None:
    with db.writing(conn):
        if not conn.execute("DELETE FROM locks WHERE year = ?", (year,)).rowcount:
            raise FarmError(f"{year} is not locked")
        conn.execute(
            "INSERT INTO audit (at, action) VALUES (?, ?)", (db.now(), f"unlock {year}: {reason}")
        )


def balances(conn: sqlite3.Connection) -> list[tuple[sqlite3.Row, int]]:
    """Each account with its balance today, counting from its opening date."""
    result = []
    for account in conn.execute("SELECT * FROM accounts ORDER BY id").fetchall():
        moved = conn.execute(
            "SELECT COALESCE(SUM(CASE"
            " WHEN to_account_id = :id THEN total_cents"
            " WHEN kind = 'income' THEN total_cents ELSE -total_cents END), 0)"
            " FROM transactions WHERE voided_at IS NULL AND :id IN (account_id, to_account_id)"
            " AND date >= :since",
            {"id": account["id"], "since": account["opening_date"] or ""},
        ).fetchone()[0]
        result.append((account, account["opening_cents"] + moved))
    return result
