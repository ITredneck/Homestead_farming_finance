# Contributing

You can use your own copy for your real farm and still contribute: your `data/` folder never goes to git.

## Set up

```
uv sync --group dev
git config core.hooksPath .githooks
```

Try changes on made-up books by pointing `FARM_DATA_DIR` at another folder:

```
FARM_DATA_DIR=/tmp/demo uv run farm init --name "Demo"                 # macOS, Linux
$env:FARM_DATA_DIR = "$env:TEMP\demo"; uv run farm init --name "Demo"  # PowerShell
```

## Before a pull request

```
uv run --group dev ruff check .
uv run --group dev ruff format .
uv run --group dev pytest
```

## Rules for the code

- **No farm data, ever.** Tests, issues and screenshots use made-up names and amounts.
- **Money is integer cents and quantities are integer thousandths.** Never floats. Split with `money.split`, so parts add up to the whole.
- **Entries are never edited or deleted.** Corrections void the old entry and add a new one.
- **Every write goes through `db.writing`**, so an entry is saved completely or not at all.
- **Database changes are new steps at the end of `db.MIGRATIONS`.** Never change an existing step: people have real books made with it.
- **No runtime dependencies**, unless there is a strong reason. It keeps installing simple.
- **Tax lines live in `tax.py`.** Check them against the IRS form for that year, and say which form in the pull request.
- **Error messages say what to do next.** Claude and people both act on them.

## What reaches people

Everyone's copy updates itself from `main` once a day, so anything merged there runs on real books by the next day. Merge only when CI passes.

If people will notice a change, add a line for it at the top of `CHANGELOG.md`, under today's date. That line is what they are shown after the update. A reworded line is shown again, so leave old ones alone.

When a command changes, update `CLAUDE.md` and the skills in `.claude/skills/` that mention it.
