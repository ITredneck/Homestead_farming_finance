"""Updates the program from git, before the first command of the day.

The updated program then runs the command. Opening the books runs any new steps in
db.MIGRATIONS, so an update that changes the database needs nothing more.
"""

import os
import re
import sqlite3
import subprocess
import sys
from datetime import date

from . import FarmError, db

# One "- " item in CHANGELOG.md. It can continue on indented lines.
_CHANGE = re.compile(r"^- (.+(?:\n[ \t]+\S.*)*)", re.M)


def due() -> bool:
    """True for the first command of the day, and only for that one."""
    if not (db.REPO / ".git").exists() or not db.db_path().exists():
        return False
    today = date.today().isoformat()
    conn = db.open_as_is()
    try:
        if db.setting(conn, "auto-update") == "off" or db.setting(conn, "update-check") == today:
            return False
        with db.writing(conn):
            # Changes nothing if another command got here first.
            claimed = conn.execute(
                "INSERT INTO settings VALUES ('update-check', ?) ON CONFLICT (key)"
                " DO UPDATE SET value = excluded.value WHERE value <> excluded.value",
                (today,),
            )
            return claimed.rowcount == 1
    except sqlite3.Error:
        return False  # the command itself will say what is wrong with the books
    finally:
        conn.close()


def run() -> bool:
    """Bring in the newest version, if there is one, and say what's new. True if it did."""
    try:
        found = _bring_in()
    except FarmError as reason:
        _say(f"Note: no update today: {reason}")
        return False
    if not found:
        return False
    before, after = found
    known = _changes(before)
    new = [change for change in _changes(after) if change not in known]
    _say("Homestead Finance was updated. " + ("What's new:" if new else "No new features."))
    for change in new:
        _say(f"  * {change}")
    if guides := _git("diff", "--name-only", before, after, "--", "CLAUDE.md", ".claude/skills"):
        _say(f"  Claude: these instructions changed, so read them again: {', '.join(guides)}")
    return True


def hand_over(argv: list[str]) -> int:
    """Run the command in the updated program. This process still has the old code loaded."""
    # Not `uv run`: on Windows it can't replace farm.exe while this one is running.
    return subprocess.run([sys.executable, "-m", "homestead_finance.cli", *argv]).returncode


def _bring_in() -> tuple[str, str] | None:
    """The commits before and after, or None if this is already the newest."""
    [branch] = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        raise FarmError(f"this copy is on the git branch '{branch}', and updates go to main")
    try:
        # Output isn't captured, because waiting for it could outlast the timeout.
        subprocess.run(
            ["git", "-C", str(db.REPO), "fetch", "--quiet"],
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=20, check=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError) as error:
        raise FarmError(
            "could not reach the project online. It tries again tomorrow, or run: git pull"
        ) from error
    before, after = _git("rev-parse", "HEAD", "@{upstream}")
    if _git("rev-list", "--count", f"{before}..{after}") == ["0"]:
        return None
    try:
        _git("merge", "--ff-only", "--quiet", after)
    except FarmError as error:
        raise FarmError(
            "a new version is ready, but git could not add it to this copy. Nothing changed. "
            f"Fix this, then run: git pull\n  {error}"
        ) from error
    return before, after


def _changes(commit: str) -> list[str]:
    try:
        text = "\n".join(_git("show", f"{commit}:CHANGELOG.md"))
    except FarmError:
        return []
    return [" ".join(change.split()).replace("**", "") for change in _CHANGE.findall(text)]


def _git(*args: str) -> list[str]:
    """The lines git printed."""
    try:
        done = subprocess.run(
            ["git", "-C", str(db.REPO), *args], capture_output=True, encoding="utf-8",
            errors="replace", stdin=subprocess.DEVNULL,
        )  # fmt: skip
    except OSError as error:
        raise FarmError(f"git did not run: {error}") from error
    if done.returncode:
        raise FarmError(" ".join(done.stderr.split()) or f"git {args[0]} failed")
    return done.stdout.splitlines()


def _say(text: str) -> None:
    # Not on stdout, where scripts read the command's own output.
    print(text, file=sys.stderr, flush=True)
