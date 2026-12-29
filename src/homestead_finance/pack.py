"""Files for other people: the year-end accountant pack and a full CSV export."""

import csv
import shutil
import sqlite3
from html import escape
from pathlib import Path

from . import FarmError, db, equipment, reports
from .money import dollars


def _cell(value: object) -> object:
    """Stop a spreadsheet from running text that starts like a formula."""
    return f"'{value}" if isinstance(value, str) and value[:1] in "=+@\t\r" and value else value


def write_csv(path: Path, header: list[str], rows: list) -> None:
    # utf-8-sig so Excel shows accents correctly.
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows([_cell(v) for v in row] for row in rows)


def _plain(cents: int | None) -> str:
    return "" if cents is None else dollars(cents).replace(",", "")


def export(conn: sqlite3.Connection) -> Path:
    """Every table as CSV, so nobody is locked in to this tool."""
    folder = db.data_dir() / "exports" / "all-data"
    folder.mkdir(parents=True, exist_ok=True)
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        " AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    for (table,) in tables:
        cursor = conn.execute(f"SELECT * FROM {table}")
        write_csv(folder / f"{table}.csv", [c[0] for c in cursor.description], cursor.fetchall())
    return folder


def year_end(conn: sqlite3.Connection, year: int) -> tuple[Path, list[str]]:
    """Build the accountant pack. Returns the zip file and what still needs sorting out."""
    lines = reports.money_lines(conn, year)
    if not lines:
        raise FarmError(f"Nothing is recorded for {year}")
    folder = db.data_dir() / "exports" / f"{year}-accountant-pack"
    if folder.exists():
        shutil.rmtree(folder)
    (folder / "receipts").mkdir(parents=True)

    receipts: dict[int, list[str]] = {}
    for row in conn.execute(
        "SELECT r.txn_id, r.path FROM receipts r JOIN transactions t ON t.id = r.txn_id"
        " WHERE t.voided_at IS NULL AND substr(t.date, 1, 4) = ? ORDER BY r.id",
        (str(year),),
    ).fetchall():
        source = db.data_dir() / row["path"]
        if source.is_file():
            shutil.copy2(source, folder / "receipts" / source.name)
            receipts.setdefault(row["txn_id"], []).append(source.name)

    form, spending = reports.schedule_f(conn, year), reports.costs(conn, year)
    questions = reports.open_questions(conn, year)
    write_csv(
        folder / "schedule-f.csv",
        ["Line", "Description", "Amount"],
        [(line, label, _plain(cents)) for line, label, cents in form.rows]
        + [("", "", "")]
        + [("32", f"Part of line 32: {name}", _plain(cents)) for name, cents in form.other]
        + [("", f"Not in totals: {name}", _plain(cents)) for name, cents in form.aside],
    )

    def detail(rows: list[sqlite3.Row]) -> list[tuple]:
        return [
            (f"T{r['txn']}", r["date"], r["kind"], r["party"], r["account"], r["category"],
             r["tax_key"], r["herd"] or r["center"], r["center"] if r["herd"] else "",
             _plain(r["amount_cents"]), _plain(r["basis_cents"]), r["note"], r["memo"],
             " ".join(receipts.get(r["txn"], [])))
            for r in rows
        ]  # fmt: skip

    header = ["Entry", "Date", "Kind", "Paid to / sold to", "Account", "Category", "Tax line",
              "For", "Animal", "Amount", "Cost basis", "Note", "Memo", "Receipts"]  # fmt: skip
    write_csv(folder / "transactions.csv", header, detail(lines))
    long_term = [r for r in lines if r["category_kind"] in ("asset", "form4797")]
    write_csv(folder / "equipment-and-breeding-stock.csv", header, detail(long_term))
    write_csv(
        folder / "equipment-list.csv",
        ["Entry", "Name", "Make", "Model", "Model year", "Serial", "Acquired",
         "Paid before these books (full price)", "Price is a guess",
         "Bought in these books (farm share)", "Household use %", "Left", "How", "Note"],
        [
            (f"E{i.row['item']}", i.row["name"], i.row["make"], i.row["model"],
             i.row["model_year"], i.row["serial"], i.acquired, _plain(i.row["paid_cents"]),
             "yes" if i.row["paid_guess"] else "",
             "; ".join(f"T{txn}: {_plain(cents)}" for txn, cents in i.bought),
             i.row["household_pct"], i.row["out_date"], i.row["out_how"],
             "; ".join(filter(None, (i.row["note"], i.row["out_note"]))))
            for i in equipment.owned_in(conn, year)
        ],
    )  # fmt: skip
    write_csv(
        folder / "costs.csv",
        ["For", "Type", "Income", "Costs", "Net", "Long-term purchases", "Cost per unit"],
        [
            (c.name, c.type, _plain(c.income), _plain(c.costs), _plain(c.net),
             _plain(c.long_term), "; ".join(f"{k}: {n}, {e}" for k, n, e in c.per_unit()))
            for c in spending
        ],
    )  # fmt: skip
    for name, view in (("herd-changes", "v_herd_events"), ("farm-log", "v_logs")):
        cursor = conn.execute(f"SELECT * FROM {view} WHERE substr(date, 1, 4) = ?", (str(year),))
        rows = cursor.fetchall()
        write_csv(folder / f"{name}.csv", [c[0] for c in cursor.description], rows)

    farm = db.setting(conn, "name") or "Farm"
    (folder / "summary.html").write_text(
        _summary(farm, form, spending, questions), encoding="utf-8"
    )
    return Path(shutil.make_archive(str(folder), "zip", folder)), questions


def _summary(
    farm: str,
    form: reports.ScheduleF,
    spending: list[reports.CenterCost],
    questions: list[str],
) -> str:
    def table(header: list[str], rows: list[tuple]) -> str:
        head = "".join(f"<th>{escape(h)}</th>" for h in header)
        body = "".join(
            "<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in row) + "</tr>" for row in rows
        )
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    def listing(items: list[str]) -> str:
        return "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>"

    parts = [
        f"<h1>{escape(farm)}: {form.year} summary</h1>",
        "<p>Cash method, prepared from the farm's own records. Not tax advice.</p>",
        "<h2>Schedule F</h2>",
        table(["Line", "Description", "Amount"], [(n, t, dollars(c)) for n, t, c in form.rows]),
    ]
    for title, items in (
        ("Line 32 detail", form.other),
        ("Not included in the totals above", form.aside),
    ):
        if items:
            rows = [(name, dollars(cents)) for name, cents in items]
            parts += [f"<h2>{title}</h2>", table(["Item", "Amount"], rows)]
    parts += ["<h2>Notes</h2>", listing(form.notes)]
    if questions:
        parts += ["<h2>Still open</h2>", listing(questions)]
    parts += [
        "<h2>Income and costs by herd, crop and product</h2>",
        table(
            ["For", "Income", "Costs", "Net", "Cost per unit"],
            [
                (c.name, dollars(c.income), dollars(c.costs), dollars(c.net),
                 "; ".join(f"{k}: {e}" for k, _, e in c.per_unit()))
                for c in spending if c.type != "household"
            ],
        ),
    ]  # fmt: skip
    style = (
        "body{font:16px/1.5 system-ui,sans-serif;max-width:50rem;margin:2rem auto;padding:0 1rem;"
        "color:#222;background:#fff}table{border-collapse:collapse;width:100%}"
        "th,td{text-align:left;padding:.35rem .6rem;border-bottom:1px solid #ddd}"
        "h2{margin-top:2rem;font-size:1.15rem}"
    )
    return (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{escape(farm)} {form.year}</title><style>{style}</style></head>"
        f"<body>{''.join(parts)}</body></html>"
    )
