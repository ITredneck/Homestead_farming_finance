---
name: farm-setup
description: Set up the books for a new farm. Use when there are no books yet, or someone says "set up my farm" or "get started".
---

# Set up a farm

Keep it short and friendly. Ask a few things at a time, and let them skip anything. Everything can be added later.

1. Run `uv run farm init --name "..."`. If `uv` is missing, help them install it from https://docs.astral.sh/uv/. Init also turns on the git hooks that keep `data/` and the farm's name out of git. If they plan to share code, offer to add their family name, road or town to `data/private-words.txt`.
2. **Money:** which accounts pay for farm things (checking, cash box, credit card, personal money)? Ask for a balance and its date, if they want balances to match the bank. `farm account add checking --kind bank --opening 1200 --as-of 2026-01-01`. Use a negative opening balance for money owed on a card.
3. **Animals:** which herds or flocks, and how many head? `farm herd add chickens --species chicken --count 24`. Name an animal only if it has its own costs or records (a milk goat, a breeding bull): `farm animal add Daisy --herd goats --how start --purpose dairy`. If the herd count already includes it, add `--already-counted`.
4. **Crops and products:** `farm center add garden --type crop`, `farm center add soap --type product`.
5. **Equipment:** tractors, trailers, tools, fencing, buildings. `farm equipment add tractor --make Acme --model T-20 --model-year 1974 --acquired 2019 --paid 4500 --guess --household 30`. Only the name is required: a year is enough for the date, `--guess` marks a price they aren't sure of, and `farm equipment edit` fills in the rest later. Small things can go in as one set ("hand tools").
6. **Shared costs:** what does the house share with the farm (power, phone, truck), and roughly what percent? Save the answers in `data/notes.md`.
7. **Logo:** do they have one, and do they want it on labels for what they sell? Ask for the picture file (in `data/inbox` is fine), then `farm label logo "PATH"`. It takes a JPG, or a PNG without a see-through background, and keeps its own copy. Black on white prints best on a label printer. No logo is fine: labels can show the farm's name instead.
8. **Backups:** ask for a folder on another drive or a cloud-synced folder, then `farm config backup-dir "PATH"`. Explain that without it, losing this computer loses the books.
9. Finish with `farm status`, and tell them they can now say things like "paid $40 at the feed store for chicken feed" or put receipt photos in `data/inbox`.

If they want to bring in earlier records from a spreadsheet, enter this year's first. Show them how you plan to map a few rows before doing the rest, and compare the final total with theirs.
