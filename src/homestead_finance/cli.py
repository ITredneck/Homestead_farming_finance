"""The `farm` command. Claude Code runs it for you; it works just as well by hand."""

import argparse
import re
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

from . import (
    FarmError,
    __version__,
    books,
    db,
    equipment,
    herd,
    labels,
    logo,
    pack,
    reports,
    skills,
    update,
)
from .money import dollars, quantity

NOTES = """# Notes about this farm

Claude reads this file at the start of every session. Keep lasting facts here, such as:
- which store a kind of purchase usually comes from, and which account pays for it
- how shared costs are split (for example: electric is 70% household, 30% chickens)
"""

PRIVATE_WORDS = """# Git refuses to commit or push anything containing these, one per line.
# The farm's name is added for you. Add others, such as a family name, road or town.
"""
# Dropped from the end of a farm's name, so "Two Oaks Farm" also protects "Two Oaks".
GENERIC = ("farm", "farms", "homestead", "ranch", "acres", "llc", "inc")


def table(header: list[str], rows: list[tuple], right: tuple[int, ...] = ()) -> None:
    if not rows:
        print("  (nothing yet)")
        return
    cells = [header, *[["" if v is None else str(v) for v in row] for row in rows]]
    widths = [max(len(row[i]) for row in cells) for i in range(len(header))]
    for number, row in enumerate(cells):
        text = [c.rjust(w) if i in right else c.ljust(w)
                for i, (c, w) in enumerate(zip(row, widths, strict=True))]  # fmt: skip
        print("  " + "  ".join(text).rstrip())
        if number == 0:
            print("  " + "  ".join("-" * w for w in widths))


# --- setting up ---------------------------------------------------------------------------


def protect_repo() -> str | None:
    """Turn on the git hooks that refuse to commit or push farm data."""
    if not (db.REPO / ".git").exists() or not (db.REPO / ".githooks").is_dir():
        return None
    git = ["git", "-C", str(db.REPO), "config"]
    try:
        current = subprocess.run([*git, "core.hooksPath"], capture_output=True, text=True)
        if current.stdout.strip() not in ("", ".githooks"):
            return f"git already uses other hooks ({current.stdout.strip()}); left them alone"
        subprocess.run([*git, "core.hooksPath", ".githooks"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as error:
        return f"could not turn on the git data guard: {error}"
    return None


def protect_name(conn: sqlite3.Connection) -> None:
    """Keep the farm's name on the list of words the git hooks refuse. Never removes any."""
    name = " ".join((db.setting(conn, "name") or "").split())
    if name.lower() in ("", "my farm"):
        return
    wanted, short = [name], name.split()
    while len(short) > 2 and short[-1].lower().strip(".,") in GENERIC:
        short = short[:-1]
        wanted.append(" ".join(short))
    path = db.data_dir() / "private-words.txt"
    text = path.read_text(encoding="utf-8-sig") if path.exists() else PRIVATE_WORDS
    listed = {line.strip().lower() for line in text.splitlines()}
    missing = [word for word in wanted if word.lower() not in listed]
    if missing:
        text = "\n".join([text.rstrip("\n"), *missing, ""])
        path.write_text(text, encoding="utf-8")


def init(args: argparse.Namespace) -> None:
    fresh = not db.db_path().exists()
    conn = db.create()
    if fresh or args.name:
        with db.writing(conn):
            conn.execute(
                "INSERT OR REPLACE INTO settings VALUES ('name', ?)", (args.name or "My farm",)
            )
    notes = db.data_dir() / "notes.md"
    if not notes.exists():
        notes.write_text(NOTES, encoding="utf-8")
    protect_name(conn)
    warning = protect_repo()
    print(f"{'Created' if fresh else 'Found'} the books for {db.setting(conn, 'name')}")
    print(f"  Data folder: {db.data_dir()} (never goes to git)")
    if warning:
        print(f"  Note: {warning}")
    if fresh:
        print("Next: add accounts (farm account add) and herds or crops (farm herd / center add)")


def config(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.key and args.value is not None:
        value = args.value
        if args.key == "backup-dir":
            folder = Path(value).expanduser().resolve()
            if not folder.is_dir():
                raise FarmError(f"There is no folder at {folder}. Create it first")
            if folder.is_relative_to(db.REPO) or folder.is_relative_to(db.data_dir()):
                raise FarmError("Pick a backup folder outside this project")
            value = str(folder)
        if args.key == "auto-update" and value not in ("on", "off"):
            raise FarmError("auto-update is either on or off")
        with db.writing(conn):
            conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (args.key, value))
        protect_name(conn)
    table(["Setting", "Value"], [tuple(r) for r in conn.execute("SELECT * FROM settings")])


def account(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.action == "add":
        with db.writing(conn):
            books.add_account(conn, args.name, args.kind, args.opening, args.as_of)
    rows = [
        (a["name"], a["kind"], "" if a["kind"] == "personal" else dollars(balance),
         a["opening_date"] or "")
        for a, balance in books.balances(conn)
    ]  # fmt: skip
    table(["Account", "Kind", "Balance", "Counted from"], rows, right=(2,))


def center(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.action == "add":
        with db.writing(conn):
            books.add_center(conn, args.name, args.type, note=args.note)
    rows = conn.execute(
        "SELECT n.name, CASE WHEN q.id IS NULL THEN n.type ELSE 'equipment' END AS type,"
        " p.name, n.note FROM centers n LEFT JOIN centers p ON p.id = n.parent_id"
        " LEFT JOIN equipment q ON q.center_id = n.id WHERE q.voided_at IS NULL"
        " ORDER BY type, n.name"
    )
    table(["Name", "Type", "Herd", "Note"], [tuple(r) for r in rows])


def category(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.action == "add":
        with db.writing(conn):
            books.add_category(conn, args.name, args.like, args.about)
    rows = conn.execute("SELECT name, kind, tax_key, about FROM categories ORDER BY id")
    table(["Category", "Kind", "Tax line", "What it covers"], [tuple(r) for r in rows])


# --- money --------------------------------------------------------------------------------


def record(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    entry = books.Entry(
        kind=args.entry_kind, date=args.date, party=args.party, account=args.account,
        total=args.total, lines=args.line, memo=args.memo, spread=args.spread,
        receipts=args.receipt, replaces=args.replaces and number(args.replaces, "T"),
        allow_duplicate=args.allow_duplicate,
    )  # fmt: skip
    show_transaction(conn, books.record(conn, entry))


def transfer(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    entry = books.Entry(
        kind="transfer", date=args.date, party="Transfer", account=args.source,
        to_account=args.target, total=args.amount, lines=[], memo=args.memo,
        allow_duplicate=args.allow_duplicate,
    )  # fmt: skip
    show_transaction(conn, books.record(conn, entry))


def show_transaction(conn: sqlite3.Connection, txn: int) -> None:
    row = conn.execute(
        "SELECT t.*, a.name AS account, b.name AS to_account FROM transactions t JOIN accounts a"
        " ON a.id = t.account_id LEFT JOIN accounts b ON b.id = t.to_account_id WHERE t.id = ?",
        (txn,),
    ).fetchone()
    if not row:
        raise FarmError(f"There is no T{txn}")
    where = row["account"] + (f" -> {row['to_account']}" if row["to_account"] else "")
    print(f"T{txn}  {row['date']}  {row['kind']}  {row['party']}  "
          f"{dollars(row['total_cents'])}  ({where})")  # fmt: skip
    if row["memo"]:
        print(f"  {row['memo']}")
    if row["voided_at"]:
        print(f"  VOIDED {row['voided_at'][:10]}: {row['void_reason']}")
    if row["replaces_id"]:
        print(f"  Replaces T{row['replaces_id']}")
    lines = conn.execute(
        "SELECT l.*, c.name AS category, n.name AS center FROM lines l JOIN categories c"
        " ON c.id = l.category_id JOIN centers n ON n.id = l.center_id WHERE txn_id = ?"
        " ORDER BY l.id",
        (txn,),
    ).fetchall()
    if lines:
        table(
            ["Amount", "Category", "For", "Note"],
            [(dollars(n["amount_cents"]), n["category"], n["center"],
              n["note"] + (f" (basis {dollars(n['basis_cents'])})"
                           if n["basis_cents"] is not None else ""))
             for n in lines],
            right=(0,),
        )  # fmt: skip
    for receipt in conn.execute("SELECT path FROM receipts WHERE txn_id = ?", (txn,)):
        print(f"  Receipt: {db.data_dir() / receipt['path']}")


def list_transactions(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    where, values = ["t.voided_at IS NULL"], []
    if args.year:
        where.append("substr(t.date, 1, 4) = ?")
        values.append(str(args.year))
    if args.account:
        where.append("? IN (t.account_id, t.to_account_id)")
        values.append(books.find(conn, "accounts", args.account)["id"])
    for table_name, column, name in (
        ("centers", "center_id", args.center),
        ("categories", "category_id", args.category),
    ):
        if name:
            where.append(f"t.id IN (SELECT txn_id FROM lines WHERE {column} = ?)")
            values.append(books.find(conn, table_name, name)["id"])
    if args.search:
        where.append(
            "(t.party LIKE ? OR t.memo LIKE ? OR t.id IN"
            " (SELECT txn_id FROM lines WHERE note LIKE ?))"
        )
        values += [f"%{args.search}%"] * 3
    rows = conn.execute(
        "SELECT t.id, t.date, t.kind, t.party, t.total_cents, a.name AS account, t.memo,"
        " (SELECT group_concat(DISTINCT c.name) FROM lines l JOIN categories c"
        " ON c.id = l.category_id WHERE l.txn_id = t.id) AS categories,"
        " (SELECT COUNT(*) FROM receipts r WHERE r.txn_id = t.id) AS receipts"
        f" FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE {' AND '.join(where)}"
        " ORDER BY t.date DESC, t.id DESC LIMIT ?",
        (*values, args.limit),
    ).fetchall()
    table(
        ["Entry", "Date", "Kind", "Who", "Amount", "Account", "Categories", "Receipt", "Memo"],
        [(f"T{r['id']}", r["date"], r["kind"], r["party"], dollars(r["total_cents"]),
          r["account"], r["categories"], "yes" if r["receipts"] else "", r["memo"])
         for r in rows],
        right=(4,),
    )  # fmt: skip
    if len(rows) == args.limit:
        print(f"  Showing the latest {args.limit}. Use --limit for more")


def number(text: str, letter: str) -> int:
    match = re.fullmatch(rf"{letter}?(\d+)", text.strip().upper())
    if not match:
        raise FarmError(f"'{text}' is not an entry. They look like {letter}12")
    return int(match[1])


def void(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    letter = args.entry.strip().upper()[:1]
    if letter not in ("T", "L", "H", "E"):
        raise FarmError(
            "Start with the letter: T12 for money, L12 for a log, H12 for a herd change, "
            "E12 for equipment"
        )
    entry = number(args.entry, letter)
    if letter == "T":
        books.void(conn, entry, args.reason)
    elif letter == "L":
        herd.void_log(conn, entry, args.reason)
    elif letter == "H":
        herd.void_event(conn, entry, args.reason)
    else:
        equipment.void(conn, entry, args.reason)
    print(f"Voided {letter}{entry}: {args.reason}")


def attach(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    entry = number(args.entry, "T")
    books.attach(conn, entry, args.file)
    show_transaction(conn, entry)


# --- animals and logs ---------------------------------------------------------------------


def herd_command(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.action == "add":
        herd.add_herd(conn, args.name, args.species, args.count, args.date)
    elif args.action == "change":
        name, count = herd.change(conn, args.name, args.number, args.how, args.date, args.note)
        print(f"{name}: {count} on {books.parse_date(args.date)}")
    elif args.action == "history":
        found = books.find(conn, "centers", args.name)
        rows = conn.execute(
            "SELECT * FROM v_herd_events WHERE herd = ? ORDER BY date, event", (found["name"],)
        ).fetchall()
        table(
            ["Entry", "Date", "What", "Change", "Animal", "Note"],
            [(f"H{r['event']}", r["date"], r["kind"], f"{r['change']:+d}", r["animal"], r["note"])
             for r in rows],
            right=(3,),
        )  # fmt: skip
        return
    table(["Herd", "Species", "Head", "Named"], reports.herds(conn), right=(2, 3))


def animal(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.action == "add":
        facts = {k: getattr(args, k) for k in
                 ("tag", "breed", "sex", "born", "dam", "sire", "origin", "purpose")}  # fmt: skip
        herd.add_animal(conn, args.name, args.herd, args.how, args.date,
                        already_counted=args.already_counted, note=args.note, **facts)  # fmt: skip
        show_animal(conn, args.name)
    elif args.action == "out":
        herd.animal_out(conn, args.name, args.how, args.date, args.note)
        show_animal(conn, args.name)
    elif args.action == "move":
        herd.animal_move(conn, args.name, args.to, args.date)
        show_animal(conn, args.name)
    elif args.action == "show":
        show_animal(conn, args.name)
    else:
        rows = conn.execute(
            "SELECT n.id, n.name, p.name AS herd, a.* FROM animals a JOIN centers n"
            " ON n.id = a.center_id JOIN centers p ON p.id = n.parent_id ORDER BY p.name, n.name"
        ).fetchall()
        listed = [(r, herd.status(conn, r["id"])) for r in rows]
        table(
            ["Name", "Herd", "Status", "Tag", "Sex", "Born", "Origin", "Purpose"],
            [(r["name"], r["herd"], status, r["tag"], r["sex"], r["born"], r["origin"],
              r["purpose"])
             for r, status in listed if args.all or status == "here"],
        )  # fmt: skip


def show_animal(conn: sqlite3.Connection, name: str) -> None:
    found = books.find(conn, "centers", name)
    facts = conn.execute("SELECT * FROM animals WHERE center_id = ?", (found["id"],)).fetchone()
    if not facts:
        raise FarmError(f"'{found['name']}' is a {found['type']}, not one animal")
    print(f"{found['name']} ({herd.status(conn, found['id'])})")
    for key in facts.keys()[1:]:
        if facts[key]:
            print(f"  {key}: {facts[key]}")
    if found["note"]:
        print(f"  note: {found['note']}")
    cost = next((a for a in reports.animals(conn) if a.name == found["name"]), None)
    if cost:
        print(
            f"  bought for {dollars(cost.bought)}, own costs {dollars(cost.own)}, "
            f"share of herd costs {dollars(cost.shared)}, income {dollars(cost.income)}"
        )
    offspring = conn.execute(
        "SELECT n.name FROM animals a JOIN centers n ON n.id = a.center_id"
        " WHERE a.dam = ? COLLATE NOCASE OR a.sire = ? COLLATE NOCASE",
        (found["name"], found["name"]),
    ).fetchall()
    if offspring:
        print(f"  offspring: {', '.join(r[0] for r in offspring)}")
    events = conn.execute(
        "SELECT * FROM v_herd_events WHERE animal = ? ORDER BY date, event", (found["name"],)
    )
    for row in events.fetchall():
        print(f"  H{row['event']}  {row['date']}  {row['kind']} ({row['herd']}) {row['note']}")
    show_logs(conn, found["name"], 10)


def show_logs(conn: sqlite3.Connection, name: str | None, limit: int, kind: str = "") -> None:
    where, values = ["1 = 1"], []
    if name:
        where.append("? IN (center, herd)")
        values.append(books.find(conn, "centers", name)["name"])
    if kind:
        where.append("kind = ?")
        values.append(kind)
    rows = conn.execute(
        f"SELECT * FROM v_logs WHERE {' AND '.join(where)} ORDER BY date DESC, log DESC LIMIT ?",
        (*values, limit),
    ).fetchall()
    for row in rows:
        amount = f" {row['quantity']:g} {row['unit']}" if row["quantity"] else ""
        holds = [f"no {p} before {row[f'hold_{p}']}" for p in ("meat", "milk", "eggs")
                 if row[f"hold_{p}"]]  # fmt: skip
        extra = f"  [{', '.join(holds)}]" if holds else ""
        print(f"  L{row['log']}  {row['date']}  {row['center']}  {row['kind']}{amount}  "
              f"{row['note']}{extra}")  # fmt: skip


def log(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    holds = {"meat": args.no_meat_before, "milk": args.no_milk_before, "eggs": args.no_eggs_before}
    entry, row = herd.log(
        conn, args.center, args.kind, args.amount, args.unit, args.date, args.note, holds
    )
    amount = f" {quantity(row['qty_milli'])} {row['unit']}" if row["qty_milli"] else ""
    print(f"L{entry}  {row['date']}  {args.center}  {args.kind}{amount}  {args.note}".rstrip())


# --- equipment ----------------------------------------------------------------------------


def equipment_command(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.action in ("add", "edit"):
        facts = {name: getattr(args, name) for name in equipment.FACTS}
        save = equipment.add if args.action == "add" else equipment.edit
        save(conn, args.name, facts, guess=args.guess, note=args.note)
    elif args.action == "out":
        equipment.out(conn, args.name, args.how, args.date, args.note)
    elif args.action == "back":
        equipment.back(conn, args.name)
    if args.action != "list":
        show_equipment(conn, args.name)
        return
    listed = [i for i in equipment.items(conn) if args.all or not i.row["out_date"]]
    table(
        ["Entry", "Name", "Make and model", "Year", "Got", "Paid", "House use", "Status"],
        [(f"E{i.row['item']}", i.row["name"],
          " ".join(filter(None, (i.row["make"], i.row["model"]))), i.row["model_year"], i.acquired,
          i.paid, percent(i.row["household_pct"]), i.status)
         for i in listed],
    )  # fmt: skip


def percent(number: int | None) -> str:
    return "" if number is None else f"{number}%"


def show_equipment(conn: sqlite3.Connection, name: str) -> None:
    name = equipment.get(conn, name)["name"]
    item = next(i for i in equipment.items(conn) if i.row["name"] == name)
    row = item.row
    print(f"E{row['item']}  {name} ({item.status})")
    for label, value in (
        ("make", row["make"]), ("model", row["model"]), ("model year", row["model_year"]),
        ("serial", row["serial"]), ("got it", item.acquired), ("paid", item.paid),
        ("house use", percent(row["household_pct"])), ("note", row["note"]),
        ("why it left", row["out_note"]),
    ):  # fmt: skip
        if value not in (None, ""):
            print(f"  {label}: {value}")
    if item.costs:
        print(f"  farm costs so far: {dollars(item.costs)}")
    if item.sold:
        print(f"  sold for: {dollars(item.sold)}")
    elif row["out_how"] == "sold":
        print(f"  No sale is recorded. When paid: farm sell ... --line 'AMOUNT; equipment-sales; "
              f"{name}'")  # fmt: skip
    show_logs(conn, name, 10)


# --- labels -------------------------------------------------------------------------------


def label(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.action == "list":
        for name in labels.names():
            try:
                made = labels.read(name)
            except FarmError as error:
                print(f"  {name}: NOT READY: {error}")
                continue
            size = " x ".join(f"{side / labels.POINTS:.4g}" for side in (made.width, made.height))
            needs = f"; needs {', '.join(made.blanks)}" if made.blanks else ""
            print(f"  {name}: {size} inches{needs}")
        if not labels.names():
            print(f"  No labels yet. They go in {labels.folder()}")
        if not labels.printer().is_file():
            print("  No label printer is set up. Labels can still be made and printed as PDFs")
        return
    if args.action == "logo":
        print(f"Logo: {logo.save(Path(args.file))}")
        print("  Put {logo} on a line of its own in a label to show it")
        return
    values = {}
    for text in args.set:
        key, equals, value = text.partition("=")
        if not equals:
            raise FarmError(f"Write --set like --set \"weight=1.25 lb\", not '{text}'")
        values[key] = value
    page = labels.make(conn, args.name, args.date, values)
    print(f"Label: {page}")
    if args.action == "print":
        labels.send(page, args.copies)


# --- reports ------------------------------------------------------------------------------


def report(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    if args.what == "animals":
        print("Lifetime costs of named animals")
        table(
            ["Animal", "Herd", "Status", "Bought for", "Own costs", "Herd share", "Income", "Net"],
            [(a.name, a.herd, a.status, dollars(a.bought), dollars(a.own), dollars(a.shared),
              dollars(a.income), dollars(a.net))
             for a in reports.animals(conn)],
            right=(3, 4, 5, 6, 7),
        )  # fmt: skip
    elif args.what == "costs":
        rows = reports.costs(conn, args.year)
        print(f"Income and costs, {args.year}")
        table(
            ["For", "Income", "Costs", "Net", "Long-term purchases"],
            [(c.name, dollars(c.income), dollars(c.costs), dollars(c.net), dollars(c.long_term))
             for c in rows],
            right=(1, 2, 3, 4),
        )  # fmt: skip
        units = [(c.name, *u) for c in rows for u in c.per_unit()]
        if units:
            print("\nCost per unit (all of its costs, divided by what it produced)")
            table(["For", "Product", "Made", "Cost"], units)
    else:
        form = reports.schedule_f(conn, args.year)
        print(f"Schedule F, {args.year}, cash method")
        rows = [(n, label, dollars(c)) for n, label, c in form.rows]
        table(["Line", "Description", "Amount"], rows, right=(2,))
        for title, items in (("Line 32 is made of", form.other), ("Left out", form.aside)):
            if items:
                print(f"\n{title}")
                table(["Item", "Amount"], [(n, dollars(c)) for n, c in items], right=(1,))
        print()
        for note in form.notes:
            print(f"  * {note}")


def status(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    year = date.today().year
    form = {line: cents for line, _, cents in reports.schedule_f(conn, year).rows}
    print(f"{db.setting(conn, 'name')}, {date.today()}")
    print(f"  {year} so far: income {dollars(form['9'])}, expenses {dollars(form['33'])}, "
          f"profit {dollars(form['34'])} (before depreciation)")  # fmt: skip
    for name, _, count, named in reports.herds(conn):
        print(f"  {name}: {count} head" + (f", {named} named" if named else ""))
    if owned := sum(not i.row["out_date"] for i in equipment.items(conn)):
        print(f"  equipment: {owned} on the list")
    for who, product, safe, note in reports.withdrawals(conn):
        print(f"  WITHDRAWAL {who}: no {product} before {safe} ({note})")
    waiting = books.inbox()
    if waiting:
        print(f"  {len(waiting)} receipt(s) waiting in the inbox: farm inbox")
    review = [q for q in reports.open_questions(conn, year) if "needs a category" in q]
    for question in review:
        print(f"  To decide: {question}")
    if mine := skills.listed():
        print(f"  Personal skills (read NAME/SKILL.md in {skills.folder()} before using one):")
        for name, about in mine:
            print(f"    {name}: {about}")
    if not db.setting(conn, "backup-dir"):
        print(
            "  Backups are only on this computer. Set a second place: farm config backup-dir PATH"
        )
    protect_name(conn)
    problem = protect_repo()
    if problem:
        print(f"  Note: {problem}")


def inbox(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    files = books.inbox()
    print(f"{len(files)} waiting in {db.data_dir() / 'inbox'}")
    for path in files:
        print(f"  {path}")


def lock(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    books.lock(conn, args.year)
    print(f"{args.year} is locked. Its money records can't change until it is unlocked")


def unlock(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    books.unlock(conn, args.year, args.reason)
    print(f"{args.year} is unlocked")


def year_end(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    target, questions = pack.year_end(conn, args.year)
    print(f"Accountant pack: {target}")
    print("  Start with summary.html (open it in a browser; print it to get a PDF)")
    if questions:
        print("Still open:")
        for question in questions:
            print(f"  * {question}")


def export(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    print(f"Every table as CSV: {pack.export(conn)}")


def backup(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    print(f"Backed up to {db.data_dir() / 'backups'}")
    if outside := db.setting(conn, "backup-dir"):
        print(f"  and to {outside}")


def check(conn: sqlite3.Connection, args: argparse.Namespace) -> None:
    problems = reports.check(conn)
    for problem in problems:
        print(f"  * {problem}")
    if problems:
        raise FarmError(f"{len(problems)} problem(s) found. Backups are in {db.data_dir()}")
    print("Everything checks out")


def sql(args: argparse.Namespace) -> None:
    header, rows = db.query(args.query)
    table(header, [tuple(r) for r in rows])


# --- the command line ---------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="farm", description="Farm and homestead books.")
    top.add_argument("--version", action="version", version=__version__)
    commands = top.add_subparsers(dest="command", required=True, metavar="COMMAND")
    this_year = date.today().year

    def add(parent, name: str, run, about: str, writes: bool = False):
        made = parent.add_parser(name, help=about, description=about)
        made.set_defaults(run=run, writes=writes)
        return made

    def group(name: str, about: str):
        return commands.add_parser(name, help=about, description=about).add_subparsers(
            dest="action", required=True, metavar="ACTION"
        )

    def when(target, required: bool = False) -> None:
        target.add_argument("--date", required=required, default="today",
                            help="YYYY-MM-DD, today or yesterday")  # fmt: skip

    made = add(commands, "init", None, "Create the data folder and books")
    made.add_argument("--name", help="The farm's name")
    add(commands, "status", status, "Where things stand, and what needs attention")

    made = add(commands, "config", config, "Show or change settings", writes=True)
    made.add_argument("key", nargs="?", choices=["name", "backup-dir", "auto-update"])
    made.add_argument("value", nargs="?")

    kinds = group("account", "Bank accounts, cash box, cards, personal money")
    made = add(kinds, "add", account, "Add an account", writes=True)
    made.add_argument("name")
    made.add_argument("--kind", required=True, choices=["bank", "cash", "card", "personal"])
    made.add_argument("--opening", default="0", help="Balance at --as-of; negative if you owe")
    made.add_argument("--as-of", help="Date of the opening balance")
    add(kinds, "list", account, "Accounts and balances")

    kinds = group("center", "Crops, products and anything else money can be for")
    made = add(kinds, "add", center, "Add a crop, product or other center", writes=True)
    made.add_argument("name")
    made.add_argument("--type", required=True, choices=["crop", "product", "overhead", "other"])
    made.add_argument("--note")
    add(kinds, "list", center, "Everything money can be for")

    kinds = group("category", "What money was spent on or earned from")
    made = add(kinds, "add", category, "Add a category", writes=True)
    made.add_argument("name")
    made.add_argument("--like", required=True, help="Existing category with the same tax line")
    made.add_argument("--about", default="", help="What it covers")
    add(kinds, "list", category, "Categories and their Schedule F lines")

    for name, entry_kind, who, about in (
        ("buy", "expense", "--from", "Record money paid out"),
        ("sell", "income", "--to", "Record money received"),
    ):
        made = add(commands, name, record, about, writes=True)
        when(made, required=True)
        made.add_argument(who, dest="party", required=True, help="Store or person")
        made.add_argument("--account", required=True, help="Which account the money moved in")
        made.add_argument("--total", required=True, help="Total on the receipt")
        made.add_argument("--line", action="append", default=[], metavar="LINE",
                          help="'AMOUNT; CATEGORY; FOR; NOTE'. FOR can be 'goats, chickens' "
                               "(even split) or 'goats 60%%, household 40%%'")  # fmt: skip
        made.add_argument("--spread", help="Tax or shipping to share across the lines")
        made.add_argument("--receipt", action="append", help="Photo or PDF; filed away for you")
        made.add_argument("--memo", default="")
        made.add_argument("--replaces", metavar="T12", help="Correct an earlier entry")
        made.add_argument("--allow-duplicate", action="store_true")
        made.set_defaults(entry_kind=entry_kind)

    made = add(commands, "transfer", transfer, "Move money between accounts", writes=True)
    when(made, required=True)
    made.add_argument("--from", dest="source", required=True)
    made.add_argument("--to", dest="target", required=True)
    made.add_argument("--amount", required=True)
    made.add_argument("--memo", default="")
    made.add_argument("--allow-duplicate", action="store_true")

    made = add(commands, "list", list_transactions, "Find money records")
    made.add_argument("--year", type=int)
    made.add_argument("--center")
    made.add_argument("--category")
    made.add_argument("--account")
    made.add_argument("--search", help="Text in the name, memo or notes")
    made.add_argument("--limit", type=int, default=30)
    made = add(commands, "show", lambda c, a: show_transaction(c, number(a.entry, "T")),
               "Show one money record")  # fmt: skip
    made.add_argument("entry", metavar="T12")
    made = add(commands, "void", void, "Cancel a record, keeping its history", writes=True)
    made.add_argument("entry", metavar="T12|L12|H12|E12")
    made.add_argument("--reason", required=True)
    add(commands, "inbox", inbox, "Receipts waiting to be recorded")
    made = add(commands, "attach", attach, "Add a receipt to an existing record", writes=True)
    made.add_argument("entry", metavar="T12")
    made.add_argument("file")

    kinds = group("herd", "Herds and flocks, by head count")
    made = add(kinds, "add", herd_command, "Add a herd or flock", writes=True)
    made.add_argument("name")
    made.add_argument("--species", required=True)
    made.add_argument("--count", type=int, default=0, help="Head on that date, if not named")
    when(made)
    made = add(kinds, "change", herd_command, "Unnamed animals arrived or left", writes=True)
    made.add_argument("name")
    made.add_argument("number", type=int, help="+12 or -2")
    made.add_argument("--how", required=True,
                      choices=[*herd.ARRIVALS, *herd.DEPARTURES, "recount"])  # fmt: skip
    made.add_argument("--note", default="")
    when(made)
    add(kinds, "list", herd_command, "Head counts today")
    made = add(kinds, "history", herd_command, "Every change to a herd")
    made.add_argument("name")

    kinds = group("animal", "Animals with a name or tag of their own")
    made = add(kinds, "add", animal, "Add a named animal", writes=True)
    made.add_argument("name")
    made.add_argument("--herd", required=True)
    made.add_argument("--how", required=True, choices=herd.ARRIVALS)
    made.add_argument("--already-counted", action="store_true",
                      help="It is already in the herd's head count")  # fmt: skip
    for fact in ("tag", "breed", "sex", "born", "dam", "sire"):
        made.add_argument(f"--{fact}")
    made.add_argument("--origin", choices=["raised", "purchased"])
    made.add_argument("--purpose", choices=["market", "breeding", "dairy", "resale", "other"])
    made.add_argument("--note", default="")
    when(made)
    made = add(kinds, "out", animal, "A named animal left", writes=True)
    made.add_argument("name")
    made.add_argument("--how", required=True, choices=herd.DEPARTURES)
    made.add_argument("--note", default="")
    when(made)
    made = add(kinds, "move", animal, "Move a named animal to another herd", writes=True)
    made.add_argument("name")
    made.add_argument("--to", required=True)
    when(made)
    made = add(kinds, "list", animal, "Named animals")
    made.add_argument("--all", action="store_true", help="Include animals that left")
    made = add(kinds, "show", animal, "One animal's facts, costs and history")
    made.add_argument("name")

    kinds = group("equipment", "Tractors, tools, trailers, buildings: what the farm owns")
    for name, about in (
        ("add", "Add something you own. A set, such as 6 gates, can be one item"),
        ("edit", "Fill in or correct facts. An empty '' clears one"),
    ):
        made = add(kinds, name, equipment_command, about, writes=True)
        made.add_argument("name")
        made.add_argument("--make")
        made.add_argument("--model")
        made.add_argument("--model-year", metavar="YEAR")
        made.add_argument("--serial")
        made.add_argument("--acquired", metavar="DATE",
                          help="When you got it: 2019, 2019-04 or 2019-04-30")  # fmt: skip
        made.add_argument("--paid", help="Full price, only if it isn't recorded with 'farm buy'")
        made.add_argument("--guess", action="store_true", help="The price is a guess")
        made.add_argument("--household", metavar="PERCENT", help="How much of its use is personal")
        made.add_argument("--note")
    made = add(kinds, "out", equipment_command, "You no longer have it", writes=True)
    made.add_argument("name")
    made.add_argument("--how", required=True, choices=equipment.DEPARTURES)
    made.add_argument("--note", default="")
    when(made)
    made = add(kinds, "back", equipment_command, "It didn't leave after all", writes=True)
    made.add_argument("name")
    made = add(kinds, "list", equipment_command, "What you own")
    made.add_argument("--all", action="store_true", help="Include equipment that left")
    made = add(kinds, "show", equipment_command, "One item's facts, costs and history")
    made.add_argument("name")

    made = add(commands, "log", log, "Log eggs, milk, harvests, treatments, weights, miles",
               writes=True)  # fmt: skip
    made.add_argument("center", help="Herd, animal, crop or equipment ('farm' for miles)")
    made.add_argument("kind", choices=[*herd.PRODUCTION, *herd.OTHER_LOGS])
    made.add_argument("amount", nargs="?")
    made.add_argument("--unit")
    made.add_argument("--note", default="")
    for product in ("meat", "milk", "eggs"):
        made.add_argument(f"--no-{product}-before", metavar="DATE", help="Medicine withdrawal")
    when(made)
    made = add(commands, "logs", lambda c, a: show_logs(c, a.center, a.limit, a.kind),
               "Show log entries")  # fmt: skip
    made.add_argument("center", nargs="?")
    made.add_argument("--kind", default="")
    made.add_argument("--limit", type=int, default=30)

    kinds = group("label", "Labels for what you sell")
    add(kinds, "list", label, "Your labels, their sizes and what each one needs")
    made = add(kinds, "logo", label, "Use a picture as the logo on your labels", writes=True)
    made.add_argument("file", help="A JPG, or a PNG without a see-through background")
    for name, about in (
        ("make", "Make a label as a PDF, to look at or print yourself"),
        ("print", "Make a label and print it on your label printer"),
    ):
        made = add(kinds, name, label, about)
        made.add_argument("name")
        made.add_argument("--set", action="append", default=[], metavar="WHAT=TEXT",
                          help="Fill in what the label asks for: 'weight=1.25 lb'")  # fmt: skip
        when(made)
        if name == "print":
            made.add_argument("--copies", type=int, default=1)

    made = add(commands, "report", report, "Schedule F, costs, or animals")
    made.add_argument("what", choices=["schedule-f", "costs", "animals"])
    made.add_argument("year", type=int, nargs="?", default=this_year)
    for name, run, about in (
        ("year-end", year_end, "Build the accountant pack"),
        ("lock", lock, "Lock a finished year"),
    ):
        add(commands, name, run, about, writes=name == "lock").add_argument("year", type=int)
    made = add(commands, "unlock", unlock, "Unlock a year (this is recorded)", writes=True)
    made.add_argument("year", type=int)
    made.add_argument("--reason", required=True)
    add(commands, "export", export, "Every table as CSV")
    add(commands, "backup", backup, "Back up now (also happens after every change)", writes=True)
    add(commands, "check", check, "Check the books for damage")
    made = add(commands, "sql", None, "Ask a read-only question. Views: v_money, v_logs, "
               "v_herd_events, v_equipment")  # fmt: skip
    made.add_argument("query")
    return top


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:] if argv is None else argv
    args = parser().parse_args(argv)
    # Not for config, so that turning updates off doesn't start one.
    if args.command != "config" and update.due() and update.run():
        return update.hand_over(argv)
    conn = None
    try:
        if args.command == "init":
            init(args)
        elif args.command == "sql":
            sql(args)
        else:
            conn = db.connect()
            args.run(conn, args)
            if args.writes:
                for warning in db.backup(conn):
                    print(f"  Warning: {warning}")
    except FarmError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        if conn:
            conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
