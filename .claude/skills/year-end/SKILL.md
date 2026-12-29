---
name: year-end
description: Close a year and build the accountant pack with Schedule F totals and receipts. Use for "year end", "taxes", "Schedule F" or "what does my accountant need".
---

# Close the year

1. `uv run farm check`, then `uv run farm inbox`. Record anything still waiting (see the `receipts` skill).
2. `uv run farm year-end YEAR` builds the pack and lists what is still open. Go through the list with them: `needs-review` entries, missing receipts, resale animals with no purchase cost.
3. Ask about things people forget:
   - the farm share of power, phone, insurance, property tax and vehicle costs or miles
   - cash sales, and food the family ate or gave away (`farm log chickens home-use 24 --unit egg`)
   - animals that died, were sold or were butchered (compare `farm herd list` with the real count)
   - equipment, buildings or breeding animals bought or sold (compare `farm equipment list` with what is really there, and fill in missing dates and prices for the big items)
4. Compare `uv run farm account list` with the bank statements. A difference means something is missing or entered twice.
5. If the year is later than the form the tool was checked against, the report says so. Compare the line numbers with the new Schedule F.
6. Build the pack again and give them the path to the zip. `summary.html` prints to PDF from any browser.
7. Once the accountant is done: `uv run farm lock YEAR`.

Depreciation, breeding stock sales (Form 4797) and the taxable part of program payments are the accountant's to decide. The pack lists them; don't calculate them.
