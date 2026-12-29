"""A small farm's whole year, checked against totals worked out by hand."""

import csv
import zipfile

import pytest

from homestead_finance import db, reports


@pytest.fixture
def year(farm, buy, sell):
    farm("center", "add", "garden", "--type", "crop")
    farm("animal", "add", "Daisy", "--herd", "goats", "--how", "bought", "--purpose", "dairy",
         "--date", "2025-02-01")  # fmt: skip
    buy("300", "300; breeding-stock; Daisy", day="2025-02-01", who="Goat Lady")
    buy("200", "200; resale-livestock; goats; 4 feeder kids", day="2025-02-02", who="Auction")
    buy("120", "120; feed; chickens", day="2025-02-03")
    buy("80", "80; feed; goats", day="2025-03-03")
    buy("45", "45; seed; garden", day="2025-03-10", who="Seeds")
    buy("100", "100; utilities; chickens 30%, household 70%", day="2025-04-01", who="Power Co")
    buy("60", "60; interest-vehicle; farm", day="2025-04-02", who="Bank")
    buy("15", "15; interest-other; farm", day="2025-04-02", who="Bank")
    buy("25", "25; market-fees; farm", day="2025-05-01", who="Market")
    buy("500", "500; equipment; farm; tiller", day="2025-05-02", who="Dealer")
    buy("33", "33; needs-review; farm; ?", day="2025-05-03", who="Mystery")
    sell("212", "200; egg-sales; chickens", "12; sales-tax; farm")
    sell("350", "350; resale-sales; goats; 3 kids; basis=150", day="2025-08-01", who="Neighbor")
    sell("90", "90; crop-sales; garden", day="2025-08-02")
    sell("75", "75; breeding-stock-sales; goats", day="2025-09-01")
    farm("log", "chickens", "eggs", "50", "--unit", "dozen", "--date", "2025-06-01")
    farm("log", "farm", "miles", "34.5", "--date", "2025-06-01")


def test_schedule_f(year, conn):
    form = reports.schedule_f(conn, 2025)
    assert [(line, cents) for line, _, cents in form.rows] == [
        ("1a", 35000), ("1b", 15000), ("1c", 20000), ("2", 29000), ("9", 49000),
        ("16", 20000), ("21b", 7500), ("26", 4500), ("30", 3000), ("32", 2500),
        ("33", 37500), ("34", 11500),
    ]  # fmt: skip
    assert dict(form.aside) == {
        "Household share (personal, not deducted)": 7000,
        "Breeding stock and equipment sold (Form 4797)": 7500,
        "Equipment and breeding stock bought (Form 4562, line 14)": 80000,
        "Bought to resell (deducted on line 1b when sold)": 20000,
        "Sales tax collected, minus what was sent in": 1200,
        "Not decided yet (needs-review)": 3300,
    }
    assert any("34.5 farm miles" in note for note in form.notes)


def test_interest_lines_changed_in_2026(farm, buy, conn):
    buy("60", "60; interest-vehicle; farm", day="2026-01-02")
    buy("15", "15; interest-other; farm", day="2026-01-02")
    lines = {line: cents for line, _, cents in reports.schedule_f(conn, 2026).rows}
    assert (lines["21b"], lines["21c"]) == (6000, 1500)


def test_cost_per_dozen(year, conn):
    chickens = next(c for c in reports.costs(conn, 2025) if c.name == "chickens")
    assert (chickens.income, chickens.costs) == (20000, 15000)
    assert chickens.per_unit() == [("eggs", "50 dozen", "3.00 per dozen")]


def test_accountant_pack(farm, year, buy):
    (db.data_dir() / "inbox" / "a.jpg").write_bytes(b"a")
    buy("7", "7; supplies; farm; =cmd()", who="<b>Store</b>", extra=["--receipt", "a.jpg"])
    out = farm("year-end", "2025")
    assert "needs a category" in out and "have no receipt" in out
    folder = db.data_dir() / "exports" / "2025-accountant-pack"
    with zipfile.ZipFile(f"{folder}.zip") as packed:
        names = packed.namelist()
    assert "summary.html" in names
    assert any(n.startswith("receipts/2025-03-01-T") for n in names)
    with (folder / "transactions.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert "'=cmd()" in [r["Note"] for r in rows]
    assert [r["Amount"] for r in rows if r["Category"] == "equipment"] == ["500.00"]
    assert "<script" not in (folder / "summary.html").read_text(encoding="utf-8")
    farm("year-end", "2025")  # building it again is fine
    farm("year-end", "2001", error="Nothing is recorded")


def test_export_and_check(farm, year):
    farm("export")
    exported = {p.stem for p in (db.data_dir() / "exports" / "all-data").glob("*.csv")}
    assert {"transactions", "lines", "animals", "v_money"} <= exported
    assert farm("check") == "Everything checks out\n"


def test_every_report_prints(farm, year):
    for command in (
        ["status"], ["report", "schedule-f", "2025"], ["report", "costs", "2025"],
        ["report", "animals"], ["list"], ["list", "--center", "goats", "--search", "feeder"],
        ["animal", "list"], ["animal", "show", "Daisy"], ["herd", "history", "goats"],
        ["logs"], ["logs", "chickens", "--kind", "eggs"], ["center", "list"],
        ["category", "list"], ["account", "list"], ["config"], ["inbox"], ["show", "T1"],
        ["equipment", "list"],
    ):  # fmt: skip
        assert farm(*command)
