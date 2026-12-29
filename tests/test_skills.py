"""Personal skills in data/skills are listed for Claude and backed up."""

import pytest

from homestead_finance import db, skills


@pytest.fixture
def skill(farm):
    def write(name, text=None):
        folder = db.data_dir() / "skills" / name
        folder.mkdir(parents=True, exist_ok=True)
        if text is not None:
            (folder / "SKILL.md").write_text(text, encoding="utf-8")
        return folder

    return write


def test_status_says_when_to_use_each_skill(farm, skill):
    assert "Personal skills" not in farm("status")
    skill("rain", "---\nname: rain\ndescription: Read the rain gauge. Use for rainfall.\n---\nHow")
    skill("__pycache__")
    out = farm("status")
    assert str(db.data_dir() / "skills") in out
    assert "    rain: Read the rain gauge. Use for rainfall.\n" in out
    assert "pycache" not in out


@pytest.mark.parametrize(
    "header",
    [
        "description: Reads it: daily",
        'description: "Reads it: daily"',
        "description: >\n  Reads it:\n  daily\nname: x",
        "name: x\ndescription: |-\n  Reads it: daily",
    ],
)
def test_ways_to_write_a_description(skill, header):
    skill("x", f"---\n{header}\n---\n\ndescription: not this one\n")
    assert skills.listed() == [("x", "Reads it: daily")]


@pytest.mark.parametrize(
    ("text", "fix"),
    [
        (None, "add a SKILL.md"),
        ("Just notes", "add a 'description:'"),
        ("---\nname: x\ndescription:\n---\n", "add a 'description:'"),
        ("---\nname: x\ndescription: >\n---\n", "add a 'description:'"),
    ],
)
def test_a_skill_claude_could_not_find_says_what_to_fix(farm, skill, text, fix):
    skill("x", text)
    assert f"x: NOT READY: {fix}" in farm("status")


def test_no_skills_folder(farm):
    (db.data_dir() / "skills").rmdir()
    assert "Personal skills" not in farm("status")


def test_outside_backup_keeps_skills_current(farm, skill, tmp_path):
    outside = tmp_path / "usb"
    outside.mkdir()
    script = skill("rain", "first") / "read.py"
    script.write_text("print(1)")
    farm("config", "backup-dir", outside)
    skill("rain", "second")
    farm("backup")
    assert (outside / "skills" / "rain" / "SKILL.md").read_text() == "second"
    assert (outside / "skills" / "rain" / "read.py").exists()
