from homestead_finance import reports


def add(farm, name, *extra, day="2025-02-01"):
    farm("animal", "add", name, "--herd", "goats", "--how", "bought", "--date", day, *extra)


def test_head_counts(farm):
    assert "chickens: 32" in farm(
        "herd", "change", "chickens", "+12", "--how", "hatched", "--date", "2025-02-01"
    )
    farm("herd", "change", "chickens", "-40", "--how", "sold", "--date", "2025-02-02",
         error="below zero")  # fmt: skip
    farm("herd", "change", "chickens", "+1", "--how", "died", error="--how is one of")
    # Leaving before they arrived doesn't fit either.
    farm("herd", "change", "chickens", "-25", "--how", "sold", "--date", "2025-01-15",
         error="below zero")  # fmt: skip


def test_naming_an_animal_already_counted(farm, conn):
    farm("animal", "add", "Henrietta", "--herd", "chickens", "--how", "start",
         "--already-counted")  # fmt: skip
    assert ("chickens", "chicken", 20, 1) in reports.herds(conn)


def test_herd_costs_are_shared_by_who_was_there(farm, buy, conn):
    add(farm, "Daisy")
    add(farm, "Clover", day="2025-03-01")
    buy("50", "50; feed; goats", day="2025-02-10")  # Daisy only
    buy("30.01", "30.01; feed; goats", day="2025-03-10")  # both
    buy("80", "80; vet; Daisy", day="2025-03-11")
    farm("animal", "out", "Clover", "--how", "sold", "--date", "2025-04-01")
    buy("20", "20; feed; goats", day="2025-04-02")  # Daisy only
    buy("9", "9; feed; goats", day="2025-01-05")  # nobody there yet
    cost = {a.name: a for a in reports.animals(conn)}
    assert (cost["Daisy"].own, cost["Daisy"].shared) == (8000, 5000 + 1501 + 2000)
    assert (cost["Clover"].shared, cost["Clover"].status) == (1500, "sold")


def test_moving_and_undoing(farm, conn):
    farm("herd", "add", "does", "--species", "goat")
    add(farm, "Daisy")
    farm("animal", "move", "Daisy", "--to", "does", "--date", "2025-06-01")
    assert ("does", "goat", 1, 1) in reports.herds(conn)
    event = conn.execute("SELECT MAX(id) FROM herd_events").fetchone()[0]
    farm("void", f"H{event}", "--reason", "wrong goat")
    assert ("goats", "goat", 1, 1) in reports.herds(conn)
    farm("animal", "out", "Daisy", "--how", "sold", "--date", "2025-07-01")
    farm("void", "H2", "--reason", "x", error="below zero")  # arrived before it left


def test_logs_keep_one_unit(farm, conn):
    farm("log", "goats", "milk", "2.5", error="Which unit?")
    farm("log", "goats", "milk", "2.5", "--unit", "gal")
    add(farm, "Daisy")
    assert "1 gal" in farm("log", "Daisy", "milk", "1")
    farm("log", "Daisy", "milk", "8", "--unit", "lb", error="kept in 'gal'")
    assert "24 egg" in farm("log", "chickens", "eggs", "2", "--unit", "dozen")
    farm("log", "chickens", "eggs", error="How much?")


def test_withdrawal_shows_until_it_is_over(farm, conn, today):
    add(farm, "Daisy")
    farm("log", "Daisy", "treatment", "--note", "dewormer", "--no-milk-before", "2099-01-01",
         "--no-meat-before", today)  # fmt: skip
    assert reports.withdrawals(conn) == [("Daisy", "milk", "2099-01-01", "dewormer")]
    assert "WITHDRAWAL Daisy: no milk before 2099-01-01" in farm("status")
    farm(
        "log", "Daisy", "treatment", "--no-milk-before", "2020-01-01", error="before the treatment"
    )
    farm("void", "L1", "--reason", "wrong goat")
    assert reports.withdrawals(conn) == []
