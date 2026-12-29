"""Farm data must not get into git, even when someone forces it."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def git(tmp_path):
    work, remote = tmp_path / "work", tmp_path / "remote.git"
    work.mkdir()

    def run(*args, ok=True):
        done = subprocess.run(["git", *args], cwd=work, capture_output=True, text=True)
        assert (done.returncode == 0) == ok, done.stdout + done.stderr
        return done.stderr

    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    run("init", "-q", "-b", "main")
    for key, value in (("user.name", "t"), ("user.email", "t@example.com"),
                       ("core.hooksPath", ".githooks"), ("commit.gpgsign", "false")):  # fmt: skip
        run("config", key, value)
    run("remote", "add", "origin", str(remote))
    shutil.copytree(ROOT / ".githooks", work / ".githooks")
    for hook in (work / ".githooks").iterdir():
        hook.chmod(0o755)
    shutil.copy2(ROOT / ".gitignore", work)
    (work / "data").mkdir()
    (work / "data" / "farm.db").write_text("private")
    (work / "receipt.JPG").write_text("private")
    run("add", ".gitignore", ".githooks")
    run("commit", "-q", "-m", "start")
    run.work = work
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


def test_this_repository_is_clean():
    subprocess.run(["sh", ".githooks/farm-data-guard", "tracked"], cwd=ROOT, check=True)
