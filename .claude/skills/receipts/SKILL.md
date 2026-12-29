---
name: receipts
description: Record the receipt photos and PDFs waiting in data/inbox. Use when someone adds receipts, says "do my receipts", or status shows receipts waiting.
---

# Record receipts

1. `uv run farm inbox` lists the files. Read each one. Claude can't open `.heic` photos: ask for a JPG (on an iPhone: Settings > Camera > Formats > Most Compatible).
2. Work out the store, the date paid, the total, how it was paid, and what each item was for. Use `data/notes.md` and `uv run farm list --search "STORE"` to see how that store was handled before.
3. Group items that share a category and a FOR into one line. Household items on a mixed receipt go to `household`.
4. Record it with `--receipt FILE`, which files the photo with the entry. Put sales tax and shipping in `--spread`.
   - "Lines add up to..." means something was misread. Look at the receipt again; never adjust a number to make it fit.
   - "Looks like T12" means it is probably recorded already. Use `farm attach T12 FILE` if that entry has no receipt.
5. Collect your questions and ask them together at the end: unreadable amounts, or items that could be farm or household. Leave those receipts in the inbox until they are answered.
6. Finish with a short list: entry number, store, amount, and what it went to.
