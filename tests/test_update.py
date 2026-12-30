"""The first command of the day updates the program, using a throwaway project and clone."""

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from homestead_finance import cli, db, update

ROOT = Path(__file__).resolve().parents[1]
STEP = '\nMIGRATIONS.append(lambda conn: conn.execute("CREATE TABLE added (x)"))\n'


def git(folder, *args):
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "-C", str(folder), *who, *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    """The project, and someone's copy of it. Made once, then copied for each test."""
    root = tmp_path_factory.mktemp("template")
    project = root / "project"
    shutil.copytree(ROOT / "src", project / "src", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("pyproject.toml", "CHANGELOG.md", "CLAUDE.md", ".gitignore"):
        shutil.copy2(ROOT / name, project)
    git(root, "init", "-q", "-b", "main", str(project))
    git(project, "add", ".")
    git(project, "commit", "-q", "-m", "start")
    git(root, "clone", "-q", str(project), str(root / "copy"))
    git(root / "copy", "config", "remote.origin.url", "../project")
    return root


@pytest.fixture
def project(template, tmp_path, monkeypatch):
    shutil.copytree(template, tmp_path / "both")
    monkeypatch.setattr(db, "REPO", tmp_path / "both" / "copy")
    monkeypatch.delenv("FARM_DATA_DIR", raising=False)
    return tmp_path / "both" / "project"


def release(project, *changes, code=""):
    log = project / "CHANGELOG.md"
    items = "".join(f"- {change}\n" for change in changes)
    log.write_text(log.read_text("utf-8").replace("\n## ", f"\n{items}\n## ", 1), "utf-8")
    with (project / "src" / "homestead_finance" / "db.py").open("a", encoding="utf-8") as file:
        file.write(code or "\n# fixed\n")
    git(project, "commit", "-q", "-a", "-m", "new version")


def test_first_command_of_the_day_updates_everything(project):
    env = {**os.environ, "PYTHONPATH": str(db.REPO / "src")}

    def farm(*args):
        command = [sys.executable, "-m", "homestead_finance.cli", *args]
        done = subprocess.run(command, env=env, capture_output=True, encoding="utf-8")
        assert done.returncode == 0, done.stderr
        return done

    farm("init", "--name", "Test Farm")
    assert farm("herd", "add", "hens", "--species", "chicken", "--count", "5").stderr == ""
    with (project / "CLAUDE.md").open("a") as file:
        file.write("New rule\n")
    release(project, "**Rain:** log the\n  rain gauge.", "Second thing.", code=STEP)
    assert farm("herd", "list").stderr == "", "it already checked today"

    books = sqlite3.connect(db.db_path())
    books.execute("UPDATE settings SET value = '2026-01-01' WHERE key = 'update-check'")
    books.commit()
    first = farm("log", "hens", "eggs", "4", "--note", "two words")
    assert first.stderr.splitlines() == [
        "Homestead Finance was updated. What's new:",
        "  * Rain: log the rain gauge.",
        "  * Second thing.",
        "  Claude: these instructions changed, so read them again: CLAUDE.md",
    ]
    assert first.stdout.startswith("L1 ")
    assert books.execute("SELECT note FROM logs").fetchall() == [("two words",)]
    steps = len(db.MIGRATIONS)
    assert books.execute("PRAGMA user_version").fetchone()[0] == steps + 1
    books.close()
    assert (db.data_dir() / "backups" / f"before-upgrade-from-v{steps}.db").exists()
    assert farm("log", "hens", "eggs", "4").stderr == ""


def test_nothing_new(project, capsys):
    assert not update.run()
    assert capsys.readouterr().err == ""
    release(project)
    assert update.run()
    assert capsys.readouterr().err == "Homestead Finance was updated. No new features.\n"


def contents():
    files = [p for p in db.REPO.rglob("*") if p.is_file() and ".git" not in p.parts]
    return {p: p.read_bytes() for p in files}


def change_a_file():
    (db.REPO / "CHANGELOG.md").write_text("mine")


def commit_something():
    git(db.REPO, "commit", "-q", "--allow-empty", "-m", "mine")


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        (change_a_file, "a new version is ready, but git could not add it"),
        (commit_something, "a new version is ready, but git could not add it"),
        (lambda: git(db.REPO, "switch", "-q", "-c", "idea"), "on the git branch 'idea'"),
        (lambda: git(db.REPO, "config", "remote.origin.url", "../gone"), "could not reach"),
    ],
)
def test_a_copy_it_cannot_update_is_left_alone(project, capsys, prepare, reason):
    release(project, "Something new.")
    prepare()
    before = contents()
    assert not update.run()
    assert reason in capsys.readouterr().err
    assert contents() == before


def test_due_once_a_day(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "REPO", tmp_path)
    monkeypatch.setenv("FARM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(cli, "protect_repo", lambda: None)
    monkeypatch.setattr(update, "run", lambda: pytest.fail("it should not update"))
    (tmp_path / ".git").mkdir()
    assert not update.due(), "no books yet"
    db.create().close()
    assert cli.main(["config", "auto-update", "maybe"]) == 1
    assert cli.main(["config", "auto-update", "off"]) == 0
    assert not update.due()
    assert cli.main(["config", "auto-update", "on"]) == 0
    assert update.due()
    assert not update.due()
    assert cli.main(["status"]) == 0
