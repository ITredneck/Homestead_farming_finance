---
name: personal-skills
description: Make, change or fix this farm's own skills and scripts in data/skills. Use when someone wants Claude to read their own file, spreadsheet, device or network drive (NAS), or wants a routine only their farm needs.
---

# Make a personal skill

First check that a skill is the right place:
- A fact or preference ("the power bill is 70% household") goes in `data/notes.md`.
- Something every farm could use belongs in the program. Offer that instead, and see `CONTRIBUTING.md`.
- A routine or script for this farm is a personal skill. Keep all of it in `data/skills/NAME/`, never in the rest of the project.

1. **Ask what you can't find out:** where the information is, when they will want it, and whether to only show it or save it in the books. If it should be saved, check that `farm` has a place for it (`uv run farm log --help`). If not, say so before you build anything.
2. **Look at the real file** before writing a script: column names, date format, units, blank rows. Don't guess them.
3. **Write the script**, if one is needed, in Python with only the standard library. Run it with `uv run python data/skills/NAME/script.py`.
   - Only read the source. Never change or move their file.
   - Print a short result, not the whole file. What it prints is sent to Anthropic.
   - Stop with a clear message if the file is missing, the network drive is offline, or a row can't be read. Never treat that as zero.
   - Change the books only with `farm` commands, never by opening `data/farm.db`.
   - No passwords in any of these files. Use a drive the computer is already signed in to.
4. **Write `SKILL.md`** like the example. The description is all Claude sees until it opens the file, so say what it does and the words they would use to ask for it.
5. **Try it.** Compare the result with a number they know, then check that `uv run farm status` lists the skill.

```
---
name: egg-counter
description: Read daily egg counts from the coop spreadsheet. Use for "get the egg counts", or before a cost-per-dozen report.
---

# Egg counts from the coop spreadsheet

Why: the counts are typed in at the coop, and the books need them for cost per dozen.
Source: //nas/farm/eggs.csv, with columns date, count

1. Find the last day already saved: `uv run farm logs chickens --kind eggs --limit 1`.
2. Run `uv run python data/skills/egg-counter/read.py --after THAT-DATE`.
3. Show the days it found. Once they agree, save each one: `uv run farm log chickens eggs COUNT --date DATE`.
```

If it saves to the books, always say how to tell what is already there, as step 1 does. `farm log` doesn't notice duplicates.
