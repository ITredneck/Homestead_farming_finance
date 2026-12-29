import csv
from datetime import date

import pytest

from homestead_finance import db, equipment, reports


@pytest.fixture
def tractor(farm):
    return farm("equipment", "add", "tractor", "--make", "Acme", "--model", "T-20", "--model-year",
                "1974", "--serial", "=123", "--acquired", "2019", "--paid", "4,500", "--guess",
                "--household", "30%", "--note", "runs rough")  # fmt: skip


def pack_rows(farm, year):
    farm("year-end", year)
    path = db.data_dir() / "exports" / f"{year}-accountant-pack" / "equipment-list.csv"
    with path.open(encoding="utf-8-sig", newline="") as file:
        return {r["Name"]: r for r in csv.DictReader(file)}


def test_add_and_list(farm, tractor):
    for text in ("E1  tractor (here)", "make: Acme", "model year: 1974", "got it: 2019",
                 "paid: about 4,500.00", "house use: 30%", "note: runs rough"):  # fmt: skip
        assert text in tractor
    farm("equipment", "add", "hand tools")  # everything else can wait
    listed = farm("equipment", "list")
    assert "Acme T-20" in listed and "hand tools" in listed
    assert "equipment: 2 on the list" in farm("status")
    kinds = dict(line.split()[:2] for line in farm("center", "list").splitlines()[2:])
    assert (kinds["tractor"], kinds["goats"]) == ("equipment", "herd")


@pytest.mark.parametrize(
    ("option", "value", "message"),
    [
        ("--acquired", "last spring", "is not a date"),
        ("--acquired", "2019-13", "is not a date"),
        ("--acquired", "2019-02-30", "is not a date"),
        ("--acquired", "20190401", "is not a date"),
        ("--acquired", "1820", "too long ago"),
        ("--acquired", str(date.today().year + 1), "in the future"),
        ("--model-year", "74", "not a model year"),
        ("--model-year", "3000", "can't be the model year"),
        ("--paid", "-5", "can't be negative"),
        ("--paid", "lots", "not an amount"),
        ("--household", "130", "not a percent"),
        ("--guess", None, "goes with a price"),
    ],
)
def test_mistakes_save_nothing(farm, conn, option, value, message):
    farm("equipment", "add", "tiller", option, *([] if value is None else [value]), error=message)
    assert equipment.items(conn) == []
    farm("equipment", "add", "tiller")  # the name is still free


def test_names_are_shared_with_everything_money_can_be_for(farm, tractor):
    farm("equipment", "add", "goats", error="already exists")
    farm("equipment", "show", "goats", error="no equipment called 'goats'")
    farm("equipment", "show", "tracter", error="Close matches: tractor")
    assert "E1" in farm("equipment", "show", "TRACTOR")


def test_edits_are_remembered(farm, tractor, conn):
    out = farm("equipment", "edit", "Tractor", "--paid", "4200", "--serial", "", "--note", "fixed")
    assert "paid: 4,200.00" in out and "serial" not in out and "note: fixed" in out
    assert "make: Acme" in out  # untouched
    [change] = [r["action"] for r in conn.execute("SELECT action FROM audit")]
    assert "serial =123 -> (blank)" in change and "paid_cents 450000 -> 420000" in change
    farm("equipment", "edit", "tractor", error="Say what to change")
    farm("equipment", "edit", "tractor", "--paid", "4200")  # nothing new
    assert conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 1
    farm("equipment", "edit", "tractor", "--paid", "", "--guess", error="goes with a price")


def test_leaving_and_coming_back(farm, tractor):
    farm("equipment", "out", "tractor", "--how", "sold", "--date", "2018-05-01", error="before you")
    out = farm("equipment", "out", "tractor", "--how", "sold", "--date", "2025-05-01")
    assert "sold 2025-05-01" in out and "No sale is recorded" in out
    assert "tractor" not in farm("equipment", "list")
    assert "tractor" in farm("equipment", "list", "--all")
    assert "equipment:" not in farm("status")
    farm("equipment", "out", "tractor", "--how", "lost", error="already left")
    farm("equipment", "edit", "tractor", "--acquired", "2026", error="before you got it")
    assert "(here)" in farm("equipment", "back", "tractor")
    farm("equipment", "back", "tractor", error="still here")


def test_money_for_equipment(farm, tractor, buy, sell, conn):
    farm("equipment", "add", "tiller")
    buy("600", "600; equipment; tiller", day="2025-02-01")
    buy("40", "40; fuel; tractor 70%, household 30%", day="2025-03-01")
    buy("60", "60; repairs; tiller", day="2025-03-02")
    out = farm("equipment", "show", "tiller")
    assert "got it: 2025-02-01" in out and "paid: 600.00 (T1)" in out
    assert "farm costs so far: 60.00" in out
    assert "farm costs so far: 28.00" in farm("equipment", "show", "tractor")
    sell("500", "500; equipment-sales; tiller", day="2025-06-01")
    out = farm("equipment", "out", "tiller", "--how", "sold", "--date", "2025-06-01")
    assert "sold for: 500.00" in out and "No sale" not in out
    cost = {c.name: c for c in reports.costs(conn, 2025)}["tiller"]
    assert (cost.type, cost.costs, cost.long_term) == ("equipment", 6000, 60000)


def test_void_frees_the_name(farm, tractor, buy):
    farm("log", "tractor", "note", "--note", "oil change")
    buy("40", "40; fuel; tractor")
    farm("void", "E1", "--reason", "typo", error="has records: T1, L1")
    farm("void", "T1", "--reason", "typo")
    farm("void", "L1", "--reason", "typo")
    farm("void", "E1", "--reason", "typo")
    farm("void", "E1", "--reason", "typo", error="no E1")
    assert "tractor" not in farm("equipment", "list", "--all") + farm("center", "list")
    assert "E2  tractor" in farm("equipment", "add", "tractor")
    assert farm("check") == "Everything checks out\n"


def test_accountant_list_covers_what_was_owned_that_year(farm, tractor, buy):
    for name, acquired, left in (("baler", "2020", "2024-12-31"), ("mower", "2020", "2025-01-01"),
                                 ("trailer", "2026", None), ("gates", None, None)):  # fmt: skip
        farm("equipment", "add", name, *(["--acquired", acquired] if acquired else []))
        if left:
            farm("equipment", "out", name, "--how", "scrapped", "--date", left)
    farm("equipment", "add", "tiller")
    farm("equipment", "add", "auger")
    buy("600", "600; equipment; tiller", day="2025-02-01")
    buy("300", "300; equipment; auger", day="2026-01-02")
    rows = pack_rows(farm, 2025)
    assert set(rows) == {"tractor", "mower", "gates", "tiller"}
    assert rows["tractor"]["Paid before these books (full price)"] == "4500.00"
    assert rows["tractor"]["Price is a guess"] == "yes"
    assert rows["tractor"]["Serial"] == "'=123"
    assert rows["tiller"]["Bought in these books (farm share)"] == "T1: 600.00"
    assert set(pack_rows(farm, 2026)) == {"tractor", "trailer", "gates", "tiller", "auger"}


def test_older_books_get_the_equipment_list(tmp_path, farm, monkeypatch):
    monkeypatch.setenv("FARM_DATA_DIR", str(tmp_path / "old"))
    steps = db.MIGRATIONS
    monkeypatch.setattr(db, "MIGRATIONS", steps[:1])
    farm("init", "--name", "Old Farm")
    farm("herd", "add", "sheep", "--species", "sheep", "--count", "5")
    monkeypatch.setattr(db, "MIGRATIONS", steps)
    assert "sheep: 5 head" in farm("status")
    assert "E1" in farm("equipment", "add", "tractor")
    assert (tmp_path / "old" / "backups" / "before-upgrade-from-v1.db").exists()
    assert farm("check") == "Everything checks out\n"
