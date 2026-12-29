"""Numbers for people: Schedule F, costs per herd or crop, animals, and what needs attention."""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from . import db, herd, tax
from .money import dollars, quantity

COSTS = ("expense", "resale")
INCOME = ("income", "form4797")


@dataclass
class ScheduleF:
    year: int
    rows: list[tuple[str, str, int]] = field(default_factory=list)  # line, label, cents
    other: list[tuple[str, int]] = field(default_factory=list)  # what line 32 is made of
    aside: list[tuple[str, int]] = field(default_factory=list)  # left out of the form's totals
    notes: list[str] = field(default_factory=list)


def money_lines(conn: sqlite3.Connection, year: int | None = None) -> list[sqlite3.Row]:
    where, args = ("WHERE year = ?", (str(year),)) if year else ("", ())
    return conn.execute(f"SELECT * FROM v_money {where} ORDER BY date, txn", args).fetchall()


def schedule_f(conn: sqlite3.Connection, year: int) -> ScheduleF:
    """Cash method: everything counts in the year it was paid. Household shares are left out."""
    report = ScheduleF(year)
    totals: dict[str, int] = defaultdict(int)
    other: dict[str, int] = defaultdict(int)
    aside: dict[str, int] = defaultdict(int)
    for line in money_lines(conn, year):
        cents = line["amount_cents"]
        if line["center_type"] == "household":
            aside["Household share (personal, not deducted)"] += (
                cents if line["kind"] == "expense" else 0
            )
        elif line["category_kind"] == "income":
            totals[line["tax_key"]] += cents
            totals["1b"] += line["basis_cents"] or 0
        elif line["category_kind"] == "expense":
            totals[line["tax_key"]] += cents
            if line["tax_key"] == "32":
                other[line["category"]] += cents
        elif line["category_kind"] == "form4797":
            aside["Breeding stock and equipment sold (Form 4797)"] += cents
        elif line["category_kind"] == "asset":
            aside["Equipment and breeding stock bought (Form 4562, line 14)"] += cents
        elif line["category_kind"] == "resale":
            aside["Bought to resell (deducted on line 1b when sold)"] += cents
        elif line["category_kind"] == "review":
            aside["Not decided yet (needs-review)"] += cents
        elif line["category"] == "sales-tax":
            aside["Sales tax collected, minus what was sent in"] += (
                cents if line["kind"] == "income" else -cents
            )

    totals["1c"] = totals["1a"] - totals["1b"]
    totals["9"] = totals["1c"] + sum(totals[k] for k in tax.INCOME_LINES)
    totals["33"] = sum(totals[k] for k in tax.EXPENSE_LINES)
    totals["34"] = totals["9"] - totals["33"]
    shown: dict[tuple[str, str], int] = {}
    for key in tax.LINES:
        if totals[key] or key in ("9", "33", "34"):
            place = tax.line_for(key, year)
            shown[place] = shown.get(place, 0) + totals[key]
    report.rows = [(line, label, cents) for (line, label), cents in shown.items()]
    report.other = sorted(other.items())
    report.aside = sorted((k, v) for k, v in aside.items() if v)

    miles = conn.execute(
        "SELECT COALESCE(SUM(qty_milli), 0) FROM logs WHERE kind = 'miles' AND voided_at IS NULL"
        " AND substr(date, 1, 4) = ?",
        (str(year),),
    ).fetchone()[0]
    report.notes.append("Lines 33 and 34 are before depreciation (line 14).")
    if miles:
        report.notes.append(
            f"{quantity(miles)} farm miles logged. Line 10 doesn't include them yet; use either "
            "the mileage rate or actual vehicle costs, not both."
        )
    if totals["3b"] or totals["4b"] or totals["6b"]:
        report.notes.append("Lines 3b, 4b and 6b assume the whole amount received is taxable.")
    if year > tax.CHECKED_YEAR:
        report.notes.append(
            f"Line numbers were checked against the {tax.CHECKED_YEAR} form. "
            f"Compare them with the {year} form."
        )
    return report


@dataclass
class CenterCost:
    name: str
    type: str
    income: int = 0
    costs: int = 0
    long_term: int = 0
    made: list[tuple[str, int, str]] = field(default_factory=list)  # kind, thousandths, unit

    @property
    def net(self) -> int:
        return self.income - self.costs

    def per_unit(self) -> list[tuple[str, str, str]]:
        """(product, amount made, cost each). Eggs are shown by the dozen."""
        result = []
        for kind, milli, unit in self.made:
            if kind == "eggs":
                milli, unit = milli // 12, "dozen"
            if milli:
                each = dollars(round(self.costs * 1000 / milli))
                result.append((kind, f"{quantity(milli)} {unit}", f"{each} per {unit}"))
        return result


def costs(conn: sqlite3.Connection, year: int) -> list[CenterCost]:
    """Income and costs per herd, crop and so on. Named animals count toward their herd."""
    found: dict[str, CenterCost] = {}
    types = {r["name"]: r["type"] for r in conn.execute("SELECT name, type FROM centers")}
    types |= {r["name"]: "equipment" for r in conn.execute("SELECT name FROM v_equipment")}

    def center(row: sqlite3.Row) -> CenterCost:
        name = row["herd"] or row["center"]
        return found.setdefault(name, CenterCost(name, types[name]))

    for line in money_lines(conn, year):
        if line["category_kind"] in INCOME:
            center(line).income += line["amount_cents"]
        elif line["category_kind"] in COSTS:
            center(line).costs += line["amount_cents"]
        elif line["category_kind"] == "asset":
            center(line).long_term += line["amount_cents"]
    marks = ", ".join("?" * len(herd.PRODUCTION))
    for row in conn.execute(
        "SELECT n.name AS center, p.name AS herd, g.kind, SUM(g.qty_milli) AS made, g.unit"
        " FROM logs g JOIN centers n ON n.id = g.center_id LEFT JOIN centers p"
        " ON p.id = n.parent_id WHERE g.voided_at IS NULL AND substr(g.date, 1, 4) = ?"
        f" AND g.kind IN ({marks}) GROUP BY COALESCE(p.id, n.id), g.kind, g.unit",
        (str(year), *herd.PRODUCTION),
    ).fetchall():
        center(row).made.append((row["kind"], row["made"], row["unit"]))
    return sorted(found.values(), key=lambda c: (c.type == "household", c.name.lower()))


@dataclass
class AnimalCost:
    name: str
    herd: str
    status: str
    bought: int = 0  # breeding or resale purchase price
    own: int = 0
    shared: int = 0
    income: int = 0

    @property
    def net(self) -> int:
        return self.income - self.bought - self.own - self.shared


def animals(conn: sqlite3.Connection) -> list[AnimalCost]:
    """Lifetime cost of each named animal: its own costs plus an even share of herd costs."""
    rows = {
        r["id"]: AnimalCost(r["name"], r["herd"], herd.status(conn, r["id"]))
        for r in conn.execute(
            "SELECT n.id, n.name, p.name AS herd FROM centers n JOIN centers p"
            " ON p.id = n.parent_id WHERE n.type = 'animal' ORDER BY p.name, n.name"
        ).fetchall()
    }
    lines = conn.execute(
        "SELECT t.date, l.center_id, n.type, l.amount_cents, c.kind FROM lines l"
        " JOIN transactions t ON t.id = l.txn_id JOIN centers n ON n.id = l.center_id"
        " JOIN categories c ON c.id = l.category_id"
        " WHERE t.voided_at IS NULL AND n.type IN ('animal', 'herd')"
    ).fetchall()
    for line in lines:
        cents, kind = line["amount_cents"], line["kind"]
        if line["type"] == "herd":
            if kind == "expense":
                shares = herd.shares_of_herd_line(conn, line["center_id"], line["date"], cents)
                for animal, share in shares.items():
                    rows[animal].shared += share
        elif kind in INCOME:
            rows[line["center_id"]].income += cents
        elif kind == "expense":
            rows[line["center_id"]].own += cents
        elif kind in ("asset", "resale"):
            rows[line["center_id"]].bought += cents
    return [r for r in rows.values() if r.status != "removed"]


def withdrawals(conn: sqlite3.Connection) -> list[tuple[str, str, str, str]]:
    """Active medicine withdrawals: (animal or herd, product, first safe date, treatment)."""
    today = date.today().isoformat()
    result = []
    for product in ("meat", "milk", "eggs"):
        for row in conn.execute(
            f"SELECT center, MAX(hold_{product}) AS safe, note FROM v_logs"
            f" WHERE hold_{product} > ? GROUP BY center",
            (today,),
        ):
            result.append((row["center"], product, row["safe"], row["note"]))
    return sorted(result)


def herds(conn: sqlite3.Connection) -> list[tuple[str, str, int, int]]:
    """(herd, species, head count today, how many of them are named)."""
    today = date.today().isoformat()
    return [
        (r["name"], r["species"] or "", herd.headcount(conn, r["id"], today),
         len(herd.members(conn, r["id"], today)))
        for r in conn.execute("SELECT * FROM centers WHERE type = 'herd' ORDER BY name").fetchall()
    ]  # fmt: skip


def open_questions(conn: sqlite3.Connection, year: int) -> list[str]:
    """Things to sort out before the year goes to the accountant."""
    found = []
    for line in money_lines(conn, year):
        what = f"T{line['txn']} {line['date']} {line['party']} {dollars(line['amount_cents'])}"
        if line["category_kind"] == "review":
            found.append(f"{what}: needs a category ({line['note'] or 'no note'})")
        if line["tax_key"] == "1a" and line["basis_cents"] == 0:
            found.append(f"{what}: resale with no purchase cost, so all of it is taxed")
    missing = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(total_cents), 0) FROM transactions t WHERE kind = 'expense'"
        " AND voided_at IS NULL AND substr(date, 1, 4) = ?"
        " AND NOT EXISTS (SELECT 1 FROM receipts r WHERE r.txn_id = t.id)",
        (str(year),),
    ).fetchone()
    if missing[0]:
        found.append(f"{missing[0]} purchases ({dollars(missing[1])}) have no receipt attached")
    return found


def check(conn: sqlite3.Connection) -> list[str]:
    """Look for damage: file corruption, broken links, totals that don't match, lost receipts."""
    problems = [r[0] for r in conn.execute("PRAGMA integrity_check") if r[0] != "ok"]
    problems += [
        f"Broken link in {r[0]}, row {r[1]}" for r in conn.execute("PRAGMA foreign_key_check")
    ]
    for row in conn.execute(
        "SELECT t.id FROM transactions t LEFT JOIN lines l ON l.txn_id = t.id"
        " WHERE t.kind <> 'transfer' GROUP BY t.id"
        " HAVING COALESCE(SUM(l.amount_cents), 0) <> t.total_cents"
    ):
        problems.append(f"T{row[0]}: the lines don't add up to the total")
    for row in conn.execute("SELECT txn_id, path FROM receipts"):
        if not (db.data_dir() / row["path"]).is_file():
            problems.append(f"T{row['txn_id']}: receipt file is missing: {row['path']}")
    return problems
