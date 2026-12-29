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

To get new features later, run `git pull`. Your books are backed up and upgraded the next time you use them.

## Your data stays yours

Everything about your farm lives in the `data/` folder on your computer:

```
data/
  farm.db      your books
  inbox/       put new receipts here
  receipts/    receipts that are recorded
  backups/     a copy for each day you make changes
  exports/     accountant packs and CSV files
  notes.md     what Claude should remember about your farm
  private-words.txt   words git must never publish
```

- **It can't slip into this repository.** Git ignores `data/`. If a file is forced in anyway, hooks stop the commit and the push. They also stop anything that mentions your farm's name. `farm init` turns the hooks on.
- **Add other private words**, such as your family name or road, to `data/private-words.txt`, one per line. The hooks can't check issues, pull requests or edits you type on GitHub's website.
- **What Claude reads is sent to Anthropic** to be processed, like anything else in Claude Code. That includes receipts and reports it opens.
- **Set a second backup place**, such as a USB drive: `uv run farm config backup-dir "E:/farm-backup"`.
- **You aren't locked in.** `uv run farm export` writes every table to CSV, and the `farm` command works without Claude.

## Contributing

Ideas, bug reports and code are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md), and [docs/design.md](docs/design.md) for how it works.

## License

[AGPL-3.0](LICENSE)
