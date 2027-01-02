---
name: labels
description: Make and print labels for what the farm sells, and set up a label printer. Use for "print 12 egg labels", "make a label for the soap", or "set up my label printer".
---

# Product labels

Each label is a text file in `data/labels`. `farm` fits the text to the label and makes a PDF of exactly that size.

```
uv run farm label list                                   # their labels, and what each one needs
uv run farm label make eggs --set size=Large             # a PDF to look at
uv run farm label print eggs --set size=Large --copies 12
uv run farm label logo "PATH/TO/logo.jpg"                # the logo that {logo} shows
```

`{date}` is today, or `--date`. Printing labels saves nothing in the books.

## Make a label

1. Ask for the label's size, what it's for, and what should be on it. Use the size printed on the roll or box.
2. **Check what the law wants on it.** Eggs, meat, poultry and home-made food have rules that differ by state and by how they're sold. Look them up on the state agriculture department's or USDA's own site, tell them what you found with the link, and don't make up permit numbers, grades, weights or claims such as "organic".
3. Write `data/labels/NAME.txt`:

   ```
   size: 2-5/8 x 1

   # Farm Eggs
   One dozen, {size}
   Packed {date}
   ~ {farm}, 12 Example Road, Anytown
   ```

   - The first line is the width, then the height, in inches (add `mm` for millimeters). The width is the side that goes across the printer.
   - `# ` is the biggest text, `## ` is big, `~ ` is small print. `---` draws a line across, and an empty line leaves a gap.
   - `{farm}` is the farm's name and `{date+30}` is 30 days after the date, for a best-by date. Check that one is allowed: some states let eggs carry only the pack date. Any other `{word}` has to be filled in with `--set` each time, such as a weight.
   - `{logo}` on a line of its own shows their logo, 40% as tall as the label. `{logo 55%}` makes it another height. Leave it off small labels, where it takes the room the words need. If they haven't added a logo yet, ask whether they have one. If it has the farm's name in it, the label doesn't need `{farm}` too.
   - Text grows to fill the label. Lines that are too long wrap.
4. Run `label make`, look at the PDF yourself, and show it to them. Fix it before printing.
5. Print **one** label first. Print the rest once they say it's right.

## Set up a label printer

Every printer is different, so the farm keeps its own script at `data/skills/label-printer/print.py`. `farm label print` runs it with two arguments: the PDF and the number of copies. Without a script, they can open the PDF and print it at "actual size".

1. Find out the model, how it's connected, and the size of the labels loaded in it. Have them install it the way its maker says, then check that the computer lists it (`Get-Printer` on Windows, `lpstat -p` on Mac and Linux).
2. Write `print.py` with only the standard library. On Mac and Linux, `lp -d PRINTER -n COPIES -o media=Custom.2.625x1in FILE` is usually enough. Windows has no command for this, so have it run a PowerShell script that draws the PDF and prints it.
   - Label printers only have black and white. Draw at the printer's own resolution (often 203 dpi) without grey edges, and don't scale.
   - If the printer is missing or off, or anything fails, say what to do and exit with an error. Never report labels that didn't print. The computer's print queue takes jobs even when a printer is off, so wait for the job to leave the queue, and cancel it if it doesn't.
   - If the driver changes the label, such as adding a watermark, send the printer's own commands to its queue instead.
   - To try it without using labels, have the script print to a file. Many label printers use readable commands, so you can check the size in there (`SIZE 66.4 mm,25.4 mm`).
3. Write `SKILL.md` next to it, as the `personal-skills` skill shows, with the model, the connection, the label size and how to fix common problems.
4. Print one test label and ask them to check that it's centered, whole, and the next label starts in the right place.
5. Put in the printer's `SKILL.md` how to make it measure the labels (often: hold the feed button until it beeps). They need that each time they load another size. Without it, a printer can feed blank labels, show an error light, or print the same label again when its cover closes.
