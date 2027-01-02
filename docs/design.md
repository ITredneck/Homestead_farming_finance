# How it works

```
you  ->  Claude Code  ->  farm (Python command)  ->  data/farm.db (SQLite)
         understands,      checks, saves,             + receipts, backups
         asks, explains    calculates
```

## Main decisions

| Decision | Why |
|---|---|
| Claude Code is the interface | Plain language beats forms for irregular farm records, and there is no app to host |
| A command between Claude and the data | Totals, splits, duplicates and dates are checked by tested code, not by a language model |
| SQLite instead of CSV files | One file that enforces links and saves all or nothing. CSV is an export |
| Single-entry with split lines, not double-entry | Enough for cash-method Schedule F, and simpler. Account balances still compare with bank statements |
| Void and re-enter | The history stays readable, and nothing disappears |
| Personal skills live in `data/skills`, and `farm status` lists them | They can hold private paths and names, so they stay out of git. Claude Code doesn't load skills from inside `data/` when it starts, and every session starts with `status` |
| The first command each day updates the program from `main` | People who keep books shouldn't need git. It only fast-forwards, so it can't overwrite local changes, and it checks before opening the books, so a fix can arrive even if they won't open. The new version then runs the command, in a new process, because the old one has the old code and database steps loaded |
| A label is a text file, and `farm` turns it into a PDF the size of the label | Anyone can reword a text file, and every system can print a PDF. Type is sized to fit, so one label works in any size. The PDF uses the fonts every PDF program has, so nothing extra is needed to make it |
| The logo is one JPG or PNG in `data/labels`, put into the PDF unchanged | A PDF can hold both kinds as they are, so no image library is needed. That rules out see-through PNGs, which would have to be redrawn, and `farm label logo` says so when one is added |
| `farm label print` runs `data/skills/label-printer/print.py` | Label printers differ in drivers, connections and quirks. Each farm's script stays private and can change without touching the program |
| No runtime dependencies | Nothing to break between `git clone` and the first entry |

## Data model

- **transactions** are money out, money in, or a transfer. Each has a date paid, a name and an account.
- **lines** split a transaction. Each has a **category** (what for, tied to a tax line) and a **center** (who for).
- **centers** are herds, animals, crops, products, `farm` and `household`. An animal belongs to a herd.
- **herd_events** are arrivals and departures. Head counts on any date come from these.
- **logs** are eggs, milk, harvests, treatments, weights, miles and notes.
- **equipment** is what the farm owns. Each item is also a center (type `other`), so fuel and repairs can be recorded for it. Facts can be edited, and the old values go in `audit`. A price typed in with `--paid` is for things bought before the books; it never counts as spending, and it is shown next to purchases in the books, not added to them.

## Two ways to look at the same money

- **Schedule F** counts what was paid in the year, by tax line. It leaves out the household share, equipment and breeding stock (listed for depreciation), and animals bought to resell. Those are deducted when sold, using the `basis=` on the sale.
- **Costs** show each herd, crop or product. A named animal's lifetime cost is its own costs plus an even share of herd costs, based on how many head were there on the day each cost was paid. In the herd's totals, an animal's costs count toward the herd it is in now.

Cost per unit is simple on purpose: all costs of the herd or crop, divided by what it produced. A herd that gives both milk and kids has its full cost counted against each.

## Not included yet

Stock on hand, recipes and batches with lot numbers, invoices, labor hours, and entry from a phone. Feed counts as a cost when it is bought, not when it is fed.
