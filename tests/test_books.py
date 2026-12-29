import sqlite3
from datetime import date, timedelta

import pytest

from homestead_finance import db, reports


def amounts(conn, txn):
    rows = conn.execute("SELECT amount_cents FROM lines WHERE txn_id = ? ORDER BY id", (txn,))
    return [r[0] for r in rows]


def test_split_between_centers(buy, conn):
    buy("100.01", "100.01; feed; chickens, goats")
    buy("50.00", "50.00; utilities; chickens 30%, household 70%", who="Power Co")
    assert amounts(conn, 1) == [5001, 5000]
    assert amounts(conn, 2) == [1500, 3500]


def test_sales_tax_is_spread_over_the_lines(buy, conn):
    buy("32.10", "10; feed; chickens", "20; supplies; farm", extra=["--spread", "2.10"])
    assert amounts(conn, 1) == [1070, 2140]


def test_refund(buy, conn):
    buy("-12.50", "-12.50; feed; chickens; returned a bag")
    assert reports.schedule_f(conn, 2025).rows[1] == ("16", "Feed", -1250)


@pytest.mark.parametrize(
    ("total", "line", "message"),
    [
        ("10", "9; feed; chickens", "off by 1.00"),
        ("10", "10; feed; chikens", "Close matches: chickens"),
        ("10", "10; food; chickens", "no category"),
        ("10", "10; feed", "should look like"),
        ("10", "10; egg-sales; chickens", "can't be used on a purchase"),
        ("10", "10; feed; chickens 60%, goats 30%", "add up to 90"),
        ("10", "10; feed; chickens 60%, goats", "every name a percent"),
        ("10", "10; feed; goats, GOATS", "twice"),
        ("0", "0; feed; goats", "can't be zero"),
    ],
)
def test_mistakes_save_nothing(buy, conn, total, line, message):
    buy(total, line, error=message)
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0


def test_no_future_dates(buy):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    buy("5", "5; feed; goats", day=tomorrow, error="in the future")


def test_duplicates_need_confirming(buy):
    buy("10", "10; feed; goats")
    buy("10", "10; feed; goats", who="feed store", error="looks like T1")
    buy("10", "10; feed; goats", extra=["--allow-duplicate"])


def test_correcting_keeps_history_and_receipt(farm, buy, conn):
    receipt = db.data_dir() / "inbox" / "photo.jpg"
    receipt.write_bytes(b"receipt")
    buy("10", "10; feed; goats", extra=["--receipt", "photo.jpg"])
    assert not receipt.exists()
    out = buy("12", "12; feed; goats", extra=["--replaces", "T1"])
    assert "Replaces T1" in out and "Receipt:" in out
    assert "VOIDED" in farm("show", "T1")
    assert [r["amount_cents"] for r in reports.money_lines(conn)] == [1200]
    buy("13", "13; feed; goats", extra=["--replaces", "T1"], error="already voided")


def test_failed_entry_leaves_the_receipt_in_the_inbox(buy):
    receipt = db.data_dir() / "inbox" / "photo.jpg"
    receipt.write_bytes(b"receipt")
    buy("10", "9; feed; goats", extra=["--receipt", "photo.jpg"], error="off by")
    assert receipt.exists()
    assert not [p for p in (db.data_dir() / "receipts").rglob("*") if p.is_file()]


def test_same_receipt_is_not_used_twice_unless_voided(farm, buy, conn):
    inbox = db.data_dir() / "inbox"
    (inbox / "a.jpg").write_bytes(b"same")
    buy("10", "10; feed; goats", extra=["--receipt", "a.jpg"])
    (inbox / "b.jpg").write_bytes(b"same")
    buy("11", "11; feed; goats", extra=["--receipt", "b.jpg"], error="already the receipt for T1")
    farm("void", "T1", "--reason", "wrong store")
    buy("11", "11; feed; goats", extra=["--receipt", "b.jpg"])
    assert [r[0] for r in conn.execute("SELECT txn_id FROM receipts")] == [2]
    assert farm("check") == "Everything checks out\n"


def test_attach_receipt_later(farm, buy):
    buy("10", "10; feed; goats")
    (db.data_dir() / "inbox" / "late.pdf").write_bytes(b"pdf")
    assert "Receipt:" in farm("attach", "T1", "late.pdf")


def test_balances(farm, buy, sell):
    buy("100", "100; feed; goats")
    sell("250", "250; egg-sales; chickens")
    farm("transfer", "--date", "2025-05-01", "--from", "checking", "--to", "card", "--amount", "40")
    farm("transfer", "--date", "2025-05-01", "--from", "card", "--to", "card", "--amount", "4",
         error="between two accounts")  # fmt: skip
    rows = farm("account", "list")
    assert "1,110.00" in rows and "40.00" in rows


def test_locked_year(farm, buy):
    buy("10", "10; feed; goats")
    farm("lock", "2025")
    buy("11", "11; feed; goats", error="2025 is locked")
    farm("void", "T1", "--reason", "x", error="2025 is locked")
    buy("11", "11; feed; goats", day="2026-01-01", extra=["--replaces", "T1"], error="is locked")
    farm("unlock", "2025", "--reason", "missed one")
    buy("11", "11; feed; goats")


def test_database_refuses_edits_and_deletes(buy, conn):
    buy("10", "10; feed; goats")
    for statement in (
        "DELETE FROM transactions",
        "DELETE FROM lines",
        "UPDATE lines SET amount_cents = 1",
        "UPDATE transactions SET total_cents = 1",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(statement)


def test_sql_is_read_only(farm, buy, tmp_path):
    buy("10", "10; feed; goats")
    assert "1000" in farm("sql", "SELECT SUM(amount_cents) AS cents FROM v_money")
    other = tmp_path / "other.db"
    for statement in (
        "DELETE FROM settings",
        "PRAGMA user_version = 9",
        f"ATTACH '{other}' AS x",
        "UPDATE settings SET value = 'x'",
    ):
        farm("sql", statement, error="did not run")
    assert not other.exists()


def test_backups(farm, buy, tmp_path):
    outside = tmp_path / "usb"
    farm("config", "backup-dir", outside, error="no folder")
    farm("config", "backup-dir", db.data_dir(), error="outside this project")
    outside.mkdir()
    farm("config", "backup-dir", outside)
    (db.data_dir() / "inbox" / "a.jpg").write_bytes(b"a")
    buy("10", "10; feed; goats", extra=["--receipt", "a.jpg"])
    [copy] = (outside / "backups").glob("farm-*.db")
    saved = sqlite3.connect(copy)
    assert saved.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 1
    saved.close()
    assert len(list((outside / "receipts").rglob("*.jpg"))) == 1
    outside.rename(tmp_path / "unplugged")
    assert "outside backup did not run" in buy("11", "11; feed; goats")


def test_old_backups_are_thinned(tmp_path):
    start = date(2025, 1, 1)
    for n in range(100):
        (tmp_path / f"farm-{start + timedelta(days=n)}.db").touch()
    db._prune(tmp_path)
    left = {p.name for p in tmp_path.iterdir()}
    assert len(left) == 32
    assert {"farm-2025-01-31.db", "farm-2025-02-28.db", "farm-2025-04-10.db"} <= left


def test_new_books_upgrade_safely(farm, conn, monkeypatch):
    before = len(db.MIGRATIONS)
    monkeypatch.setattr(
        db, "MIGRATIONS", [*db.MIGRATIONS, lambda c: c.execute("CREATE TABLE x (y)")]
    )
    upgraded = db.connect()
    assert upgraded.execute("PRAGMA user_version").fetchone()[0] == before + 1
    upgraded.close()
    assert (db.data_dir() / "backups" / f"before-upgrade-from-v{before}.db").exists()
    monkeypatch.undo()


def test_farm_name_joins_the_private_words(farm):
    words = db.data_dir() / "private-words.txt"
    assert words.read_text(encoding="utf-8").splitlines()[-1] == "Test Farm"
    words.write_text("Elm Road\n", encoding="utf-8")
    farm("config", "name", "Two Oaks Farm")
    farm("status")
    kept = ["Elm Road", "Two Oaks Farm", "Two Oaks"]
    assert words.read_text(encoding="utf-8").splitlines() == kept
