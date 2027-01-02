"""Where the data lives, how it is opened, migrated and backed up."""

import os
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from . import FarmError, tax

REPO = Path(__file__).resolve().parents[2]

SCHEMA_1 = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT;

CREATE TABLE accounts (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind TEXT NOT NULL CHECK (kind IN ('bank', 'cash', 'card', 'personal')),
  opening_cents INTEGER NOT NULL DEFAULT 0,
  opening_date TEXT
) STRICT;

CREATE TABLE categories (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind TEXT NOT NULL,
  tax_key TEXT NOT NULL,
  about TEXT NOT NULL
) STRICT;

-- A center is anything money can be for: a herd, one animal, a crop, the household...
CREATE TABLE centers (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  type TEXT NOT NULL
    CHECK (type IN ('overhead', 'household', 'herd', 'animal', 'crop', 'product', 'other')),
  parent_id INTEGER REFERENCES centers(id),
  species TEXT,
  note TEXT
) STRICT;

CREATE TABLE animals (
  center_id INTEGER PRIMARY KEY REFERENCES centers(id),
  tag TEXT, breed TEXT, sex TEXT, born TEXT, dam TEXT, sire TEXT,
  origin TEXT NOT NULL CHECK (origin IN ('raised', 'purchased')),
  purpose TEXT NOT NULL CHECK (purpose IN ('market', 'breeding', 'dairy', 'resale', 'other'))
) STRICT;

CREATE TABLE transactions (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'transfer')),
  party TEXT NOT NULL,
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  to_account_id INTEGER REFERENCES accounts(id),
  total_cents INTEGER NOT NULL,
  memo TEXT NOT NULL DEFAULT '',
  replaces_id INTEGER REFERENCES transactions(id),
  created_at TEXT NOT NULL,
  voided_at TEXT,
  void_reason TEXT,
  CHECK ((kind = 'transfer') = (to_account_id IS NOT NULL))
) STRICT;
CREATE INDEX transactions_date ON transactions(date);

CREATE TABLE lines (
  id INTEGER PRIMARY KEY,
  txn_id INTEGER NOT NULL REFERENCES transactions(id),
  category_id INTEGER NOT NULL REFERENCES categories(id),
  center_id INTEGER NOT NULL REFERENCES centers(id),
  amount_cents INTEGER NOT NULL,
  basis_cents INTEGER,
  note TEXT NOT NULL DEFAULT ''
) STRICT;
CREATE INDEX lines_txn ON lines(txn_id);
CREATE INDEX lines_center ON lines(center_id);

CREATE TABLE receipts (
  id INTEGER PRIMARY KEY,
  txn_id INTEGER NOT NULL REFERENCES transactions(id),
  path TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,
  added_at TEXT NOT NULL
) STRICT;

CREATE TABLE herd_events (
  id INTEGER PRIMARY KEY,
  batch INTEGER NOT NULL,          -- events recorded together are voided together
  date TEXT NOT NULL,
  herd_id INTEGER NOT NULL REFERENCES centers(id),
  animal_id INTEGER REFERENCES centers(id),
  kind TEXT NOT NULL,
  change INTEGER NOT NULL CHECK (change <> 0),
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  voided_at TEXT,
  void_reason TEXT
) STRICT;
CREATE INDEX herd_events_herd ON herd_events(herd_id, date);

CREATE TABLE logs (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  center_id INTEGER NOT NULL REFERENCES centers(id),
  kind TEXT NOT NULL,
  qty_milli INTEGER,
  unit TEXT,
  note TEXT NOT NULL DEFAULT '',
  hold_meat TEXT, hold_milk TEXT, hold_eggs TEXT,   -- withdrawal: first safe date
  created_at TEXT NOT NULL,
  voided_at TEXT,
  void_reason TEXT
) STRICT;
CREATE INDEX logs_center ON logs(center_id, kind, date);

CREATE TABLE locks (year INTEGER PRIMARY KEY, locked_at TEXT NOT NULL) STRICT;
CREATE TABLE audit (id INTEGER PRIMARY KEY, at TEXT NOT NULL, action TEXT NOT NULL) STRICT;

-- Records are corrected by voiding and re-entering, never by deleting or changing amounts.
CREATE TRIGGER keep_transactions BEFORE DELETE ON transactions
  BEGIN SELECT RAISE(ABORT, 'transactions are never deleted; void them'); END;
CREATE TRIGGER keep_lines BEFORE DELETE ON lines
  BEGIN SELECT RAISE(ABORT, 'lines are never deleted; void the transaction'); END;
CREATE TRIGGER fixed_lines BEFORE UPDATE ON lines
  BEGIN SELECT RAISE(ABORT, 'lines never change; void the transaction'); END;
CREATE TRIGGER fixed_transactions
  BEFORE UPDATE OF date, kind, account_id, to_account_id, total_cents ON transactions
  BEGIN SELECT RAISE(ABORT, 'transactions never change; void and re-enter'); END;

-- Views for questions. They leave out voided records.
CREATE VIEW v_money AS
  SELECT t.id AS txn, t.date, substr(t.date, 1, 4) AS year, t.kind, t.party, a.name AS account,
         c.name AS category, c.kind AS category_kind, c.tax_key, n.name AS center,
         n.type AS center_type, p.name AS herd, l.amount_cents, l.basis_cents, l.note, t.memo
  FROM lines l JOIN transactions t ON t.id = l.txn_id JOIN accounts a ON a.id = t.account_id
  JOIN categories c ON c.id = l.category_id JOIN centers n ON n.id = l.center_id
  LEFT JOIN centers p ON p.id = n.parent_id
  WHERE t.voided_at IS NULL;
CREATE VIEW v_logs AS
  SELECT g.id AS log, g.date, substr(g.date, 1, 4) AS year, n.name AS center, p.name AS herd,
         g.kind, g.qty_milli / 1000.0 AS quantity, g.unit, g.note,
         g.hold_meat, g.hold_milk, g.hold_eggs
  FROM logs g JOIN centers n ON n.id = g.center_id LEFT JOIN centers p ON p.id = n.parent_id
  WHERE g.voided_at IS NULL;
CREATE VIEW v_herd_events AS
  SELECT e.id AS event, e.date, h.name AS herd, n.name AS animal, e.kind, e.change, e.note
  FROM herd_events e JOIN centers h ON h.id = e.herd_id LEFT JOIN centers n ON n.id = e.animal_id
  WHERE e.voided_at IS NULL;
"""


def _first(conn: sqlite3.Connection) -> None:
    for statement in _statements(SCHEMA_1):
        conn.execute(statement)
    conn.executemany(
        "INSERT INTO categories (name, kind, tax_key, about) VALUES (?, ?, ?, ?)", tax.CATEGORIES
    )
    conn.execute("INSERT INTO centers (name, type) VALUES ('farm', 'overhead')")
    conn.execute("INSERT INTO centers (name, type) VALUES ('household', 'household')")


# An item is also a center, so fuel and repairs can be recorded for it. The center's type is
# 'other' because the list of types above can't grow without rebuilding the table.
SCHEMA_2 = """
CREATE TABLE equipment (
  id INTEGER PRIMARY KEY,
  center_id INTEGER NOT NULL UNIQUE REFERENCES centers(id),
  make TEXT, model TEXT, model_year INTEGER, serial TEXT,
  acquired TEXT,                   -- 2019, 2019-04 or 2019-04-30: as much as they know
  paid_cents INTEGER CHECK (paid_cents >= 0),   -- when the purchase isn't a transaction here
  paid_guess INTEGER NOT NULL DEFAULT 0 CHECK (paid_guess IN (0, 1)),
  household_pct INTEGER CHECK (household_pct BETWEEN 0 AND 100),
  out_date TEXT, out_how TEXT, out_note TEXT,
  created_at TEXT NOT NULL,
  voided_at TEXT,
  void_reason TEXT,
  CHECK ((out_date IS NULL) = (out_how IS NULL))
) STRICT;
CREATE VIEW v_equipment AS
  SELECT q.id AS item, n.name, q.make, q.model, q.model_year, q.serial, q.acquired, q.paid_cents,
         q.paid_guess, q.household_pct, q.out_date, q.out_how, q.out_note, n.note
  FROM equipment q JOIN centers n ON n.id = q.center_id
  WHERE q.voided_at IS NULL;
"""


def _equipment(conn: sqlite3.Connection) -> None:
    for statement in _statements(SCHEMA_2):
        conn.execute(statement)


# Only ever add to the end of this list. People's existing books run each new step once.
MIGRATIONS = [_first, _equipment]


def _statements(script: str) -> Iterator[str]:
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""


def data_dir() -> Path:
    if override := os.environ.get("FARM_DATA_DIR"):
        return Path(override).expanduser().resolve()
    return (REPO if (REPO / "pyproject.toml").exists() else Path.cwd()) / "data"


def db_path() -> Path:
    return data_dir() / "farm.db"


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def open_as_is() -> sqlite3.Connection:
    """Open the books without upgrading them. Commands use connect()."""
    conn = sqlite3.connect(db_path(), isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create() -> sqlite3.Connection:
    root = data_dir()
    for folder in ("inbox", "receipts", "backups", "exports", "labels", "skills"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    return _migrated(open_as_is())


def connect() -> sqlite3.Connection:
    if not db_path().exists():
        raise FarmError(f"No books yet in {data_dir()}. Start with: uv run farm init --name NAME")
    return _migrated(open_as_is())


def _migrated(conn: sqlite3.Connection) -> sqlite3.Connection:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        conn.close()
        raise FarmError("These books were made by a newer version. Update with: git pull")
    if 0 < version < len(MIGRATIONS):
        snapshot(conn, data_dir() / "backups" / f"before-upgrade-from-v{version}.db")
    for number, step in enumerate(MIGRATIONS[version:], start=version + 1):
        with writing(conn):
            step(conn)
            conn.execute(f"PRAGMA user_version = {number}")
    return conn


@contextmanager
def writing(conn: sqlite3.Connection) -> Iterator[None]:
    """All changes happen inside one of these: everything is saved, or nothing is."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def query(sql: str) -> tuple[list[str], list[sqlite3.Row]]:
    """Run one read-only query. Anything that could change data is refused by SQLite itself."""
    connect().close()
    conn = sqlite3.connect(f"{db_path().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
    allowed.add(sqlite3.SQLITE_RECURSIVE)
    conn.set_authorizer(
        lambda action, *_: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY
    )
    try:
        cursor = conn.execute(sql)
        return [c[0] for c in cursor.description or []], cursor.fetchall()
    except sqlite3.Error as error:
        raise FarmError(f"That query did not run: {error}") from error
    finally:
        conn.close()


def setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def snapshot(conn: sqlite3.Connection, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    copy = sqlite3.connect(partial)
    try:
        conn.backup(copy)
    finally:
        copy.close()
    partial.replace(target)


def backup(conn: sqlite3.Connection) -> list[str]:
    """Refresh today's backup, here and in the outside folder if one is set. Returns warnings."""
    root = data_dir()
    today = root / "backups" / f"farm-{date.today()}.db"
    snapshot(conn, today)
    _prune(root / "backups")
    outside = setting(conn, "backup-dir")
    if not outside:
        return []
    try:
        target = Path(outside)
        if not target.is_dir():
            raise FileNotFoundError(f"{target} is not there")
        (target / "backups").mkdir(exist_ok=True)
        shutil.copy2(today, target / "backups" / today.name)
        _prune(target / "backups")
        for source in (root / "receipts").rglob("*"):
            copy = target / "receipts" / source.relative_to(root / "receipts")
            if source.is_file() and not copy.exists():
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, copy)
        if (root / "notes.md").exists():
            shutil.copy2(root / "notes.md", target / "notes.md")
        skip = shutil.ignore_patterns("__pycache__")
        for name in ("labels", "skills"):
            if (root / name).is_dir():
                shutil.copytree(root / name, target / name, ignore=skip, dirs_exist_ok=True)
    except OSError as error:
        return [f"Saved, but the outside backup did not run: {error}"]
    return []


def _prune(folder: Path) -> None:
    """Keep the last 30 daily backups, plus the last one of every month."""
    daily = sorted(folder.glob("farm-????-??-??.db"))
    month_ends = {p.name[5:12]: p for p in daily}
    for old in daily[:-30]:
        if month_ends[old.name[5:12]] != old:
            old.unlink()
