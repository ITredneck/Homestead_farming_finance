from datetime import date

import pytest

from homestead_finance import cli, db, update


@pytest.fixture
def farm(tmp_path, monkeypatch, capsys):
    """Runs `farm` commands against throwaway books. Returns the output; fails on an error."""
    monkeypatch.setenv("FARM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(cli, "protect_repo", lambda: None)
    monkeypatch.setattr(update, "due", lambda: False)

    def run(*args: str, error: str | None = None) -> str:
        code = cli.main([str(a) for a in args])
        out, err = capsys.readouterr()
        if error is None:
            assert code == 0, err
            return out
        assert code == 1, out
        assert error in err
        return err

    run("init", "--name", "Test Farm")
    run("account", "add", "checking", "--kind", "bank", "--opening", "1000", "--as-of",
        "2025-01-01")  # fmt: skip
    run("account", "add", "card", "--kind", "card")
    run("herd", "add", "chickens", "--species", "chicken", "--count", "20", "--date", "2025-01-01")
    run("herd", "add", "goats", "--species", "goat", "--date", "2025-01-01")
    return run


@pytest.fixture
def buy(farm):
    def run(total, *lines, day="2025-03-01", who="Feed Store", error=None, extra=()):
        flags = [part for line in lines for part in ("--line", line)]
        return farm("buy", "--date", day, "--from", who, "--account", "checking", "--total", total,
                    *flags, *extra, error=error)  # fmt: skip

    return run


@pytest.fixture
def sell(farm):
    def run(total, *lines, day="2025-04-01", who="Market", error=None, extra=()):
        flags = [part for line in lines for part in ("--line", line)]
        return farm("sell", "--date", day, "--to", who, "--account", "checking", "--total", total,
                    *flags, *extra, error=error)  # fmt: skip

    return run


@pytest.fixture
def conn(farm):
    opened = db.connect()
    yield opened
    opened.close()


@pytest.fixture
def today():
    return date.today().isoformat()
