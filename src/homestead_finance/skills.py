"""Personal skills: instructions and scripts for this farm only, kept in data/skills.

Claude Code doesn't load skills from inside data/ when it starts, so `farm status` lists them.
"""

import re
from pathlib import Path

from . import db

_HEADER = re.compile(r"\s*---[ \t]*\n(.*?)\n---", re.S)
# The value can continue on indented lines, as in 'description: >'.
_DESCRIPTION = re.compile(r"^description:(.*(?:\n[ \t]+.*)*)", re.M)


def folder() -> Path:
    return db.data_dir() / "skills"


def listed() -> list[tuple[str, str]]:
    """Each skill's name and when to use it, or what to fix if it doesn't say."""
    if not folder().is_dir():
        return []
    return [
        (path.name, _about(path / "SKILL.md"))
        for path in sorted(folder().iterdir())
        if path.is_dir() and not path.name.startswith((".", "_"))
    ]


def _about(guide: Path) -> str:
    if not guide.is_file():
        return "NOT READY: add a SKILL.md that says when and how to use it"
    header = _HEADER.match(guide.read_text(encoding="utf-8-sig", errors="replace"))
    found = _DESCRIPTION.search(header[1]) if header else None
    words = found[1].split() if found else []
    if words and re.fullmatch(r"[>|][+-]?", words[0]):
        words = words[1:]
    about = " ".join(words).strip("\"'")
    return about or "NOT READY: add a 'description:' to the top of SKILL.md for when to use it"
