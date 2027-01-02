# Homestead Finance

Keep your farm or homestead's books by talking to [Claude Code](https://claude.com/claude-code).

> "Paid $84.50 at the feed store, half chickens, half goats."
> "Sold 9 dozen eggs at the stand for $36 cash."
> "Do my receipts."
> "What does a dozen eggs cost me?"

Claude works out what you mean. A small program checks it, saves it, and does all the math.

## What it does

- **Money:** purchases, sales and transfers, split between animals, crops, products and your household.
- **Receipts:** put photos or PDFs in a folder, and Claude reads them and files them with the entry.
- **Animals:** head counts, named animals, treatments with withdrawal dates, weights, eggs and milk.
- **Equipment:** what you own, when you got it, what you paid, and what it costs to run.
- **Labels:** labels for what you sell, in any size, with your logo and the dates filled in.
- **Costs:** what each herd or crop costs and earns, cost per dozen or gallon, lifetime cost of one animal.
- **Taxes (US):** Schedule F totals (cash method) and a year-end pack for your accountant, with every receipt.

It isn't tax advice. Have your accountant check the results.

## Get started

You need [Claude Code](https://claude.com/claude-code), [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/getting-started/installation/), which takes care of Python.

```
git clone https://github.com/ITredneck/Homestead_farming_finance.git
cd Homestead_farming_finance
claude
```

Then say **"set up my farm"**. The first time Claude runs `uv run farm`, it asks for permission; you can choose not to be asked again.

## Updates

The first time you use your books each day, the program checks this repository for a newer version. If there is one, the program updates itself, backs up and upgrades your books if they need it, and Claude tells you what's new. [CHANGELOG.md](CHANGELOG.md) has the full list.

- **It never overwrites your changes.** If you changed the program yourself and git can't add the update cleanly, it says so and leaves your copy alone.
- **To update by hand instead**, run `uv run farm config auto-update off`, and `git pull` when you want the newest version.
- **If your copy has no `CHANGELOG.md`**, it's from before automatic updates. Run `git pull` once to get them.

## Your data stays yours

Everything about your farm lives in the `data/` folder on your computer:

```
data/
  farm.db      your books
  inbox/       put new receipts here
  receipts/    receipts that are recorded
  backups/     a copy for each day you make changes
  exports/     accountant packs, CSV files and labels to print
  labels/      what your product labels say, and your logo
  notes.md     what Claude should remember about your farm
  skills/      your own instructions and scripts for Claude
  private-words.txt   words git must never publish
```

- **It can't slip into this repository.** Git ignores `data/`. If a file is forced in anyway, hooks stop the commit and the push. They also stop anything that mentions your farm's name. `farm init` turns the hooks on.
- **Add other private words**, such as your family name or road, to `data/private-words.txt`, one per line. The hooks can't check issues, pull requests or edits you type on GitHub's website.
- **What Claude reads is sent to Anthropic** to be processed, like anything else in Claude Code. That includes receipts and reports it opens.
- **Set a second backup place**, such as a USB drive: `uv run farm config backup-dir "E:/farm-backup"`.
- **You aren't locked in.** `uv run farm export` writes every table to CSV, and the `farm` command works without Claude.

## Make it your own

Three places in `data/` change how Claude works for you, and none of them go to git:

- **Facts and preferences** go in `notes.md`, which Claude reads every session. Just say "remember that the power bill is 70% household".
- **Your own scripts and routines** go in `skills/`. Say something like "make a skill that reads the egg counts from the spreadsheet on my NAS", and Claude writes it with you.
- **Your labels** go in `labels/`, one text file each, along with your logo. To add the logo, give Claude the picture and say "use this as our logo". If you have a label printer, Claude helps you write the small script that prints on it. That script is yours too, in `skills/label-printer/`.

Each skill is a folder with a `SKILL.md`. Its description tells Claude when to use it, and the rest says how. `farm status` lists your skills at the start of a session, so Claude knows what you have. Only add scripts you trust: they run on your computer like any other program.

## Contributing

Ideas, bug reports and code are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md), and [docs/design.md](docs/design.md) for how it works.

## License

[AGPL-3.0](LICENSE)
