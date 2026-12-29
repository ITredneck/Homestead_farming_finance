"""Farm data must not get into git, even when someone forces it."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


CONFIG = """[user]
    name = t
    email = t@example.com
[core]
    hooksPath = .githooks
[commit]
    gpgsign = false
[remote "origin"]
    url = ../remote.git
    fetch = +refs/heads/*:refs/remotes/origin/*
"""


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    """A small repository with the hooks on. Made once, then copied for each test."""
    root = tmp_path_factory.mktemp("template")
    work = root / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(root / "remote.git")], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    with (work / ".git" / "config").open("a") as file:
        file.write(CONFIG)
    shutil.copytree(ROOT / ".githooks", work / ".githooks")
    for hook in (work / ".githooks").iterdir():
        hook.chmod(0o755)
    shutil.copy2(ROOT / ".gitignore", work)
    subprocess.run(["git", "add", ".gitignore", ".githooks"], cwd=work, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "start"], cwd=work, check=True)
    (work / "data").mkdir()
    (work / "data" / "farm.db").write_text("private")
    (work / "receipt.JPG").write_text("private")
    return root


@pytest.fixture
def git(template, tmp_path, monkeypatch):
    monkeypatch.delenv("FARM_DATA_DIR", raising=False)
    root = tmp_path / "copy"
    shutil.copytree(template, root)

    def run(*args, ok=True):
        done = subprocess.run(["git", *args], cwd=root / "work", capture_output=True, text=True)
        assert (done.returncode == 0) == ok, done.stdout + done.stderr
        return done.stderr

    run.work = root / "work"
    return run


def test_data_is_ignored(git):
    git("add", "data", ok=False)


@pytest.mark.parametrize("name", ["data/farm.db", "receipt.JPG"])
def test_forced_commit_is_refused(git, name):
    git("add", "-f", name)
    assert "private farm data" in git("commit", "-m", "oops", ok=False)


def test_push_is_refused_even_after_the_file_was_removed(git):
    git("push", "-q", "origin", "main")
    git("add", "-f", "data/farm.db")
    git("commit", "-q", "--no-verify", "-m", "oops")
    git("rm", "-q", "--cached", "data/farm.db")
    git("commit", "-q", "-m", "removed")
    assert "data/farm.db" in git("push", "origin", "main", ok=False)


@pytest.fixture
def named(git):
    words = "# comment\r\nBlue Gate Farm\r\n\r\nRed Cow\r\nCaf\u00e9 Lane\r\n"
    (git.work / "data" / "private-words.txt").write_bytes(words.encode())

    def write(text, name="README.md"):
        (git.work / name).write_text(text, encoding="utf-8")
        git("add", name)

    git.write = write
    return git


@pytest.mark.parametrize(
    "text",
    [
        "Books for BLUE GATE farm",
        "blue-gate-farm.example",
        "BlueGateFarmBooks",
        "the red cow",
        "caf\u00e9 lane",
    ],
)
def test_name_in_a_file_is_refused(named, text):
    named.write(f"Hello\n{text}\n")
    assert "README.md: " in named("commit", "-m", "docs", ok=False)


def test_name_in_a_file_name_or_message_is_refused(named):
    named.write("fine", name="blue_gate_farm.md")
    assert "private word" in named("commit", "-m", "docs", ok=False)
    named("rm", "-q", "--cached", "blue_gate_farm.md")
    named("commit", "--allow-empty", "-m", "Fix it", "-m", "- for Blue Gate Farm", ok=False)


def test_ordinary_text_is_fine(named):
    named.write("A shared cow, a blue gate and a farm. # comment\n")
    named("commit", "-q", "-m", "docs: a shared cow")
    named("push", "-q", "origin", "main")


def test_push_checks_names_too(named):
    named("push", "-q", "origin", "main")
    named.write("Blue Gate Farm")
    named("commit", "-q", "--no-verify", "-m", "oops")
    named.write("Fixed")
    named("commit", "-q", "-m", "removed")
    assert "Blue Gate Farm" in named("push", "origin", "main", ok=False)
    named("reset", "-q", "--hard", "origin/main")
    named("push", "-q", "origin", "HEAD:refs/heads/blue-gate-farm", ok=False)


def test_this_repository_is_clean():
    subprocess.run(["sh", ".githooks/farm-data-guard", "tracked"], cwd=ROOT, check=True)
