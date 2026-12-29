"""US Schedule F (Form 1040) lines and the categories that feed them.

Checked against the final 2026 form (created 4/24/26). For 2026 the IRS added line 21b,
"Vehicle loan", and moved "Other" interest to 21c. Before that, 21b was "Other".
When a new form comes out: update LINES, add the old numbers to `line_for`, raise CHECKED_YEAR.
"""

CHECKED_YEAR = 2026

LINES = {
    "1a": "Sales of purchased livestock and other resale items",
    "1b": "Cost or other basis of items on line 1a",
    "1c": "Line 1a minus line 1b",
    "2": "Sales of livestock, produce, grains and other products you raised",
    "3b": "Cooperative distributions",
    "4b": "Agricultural program payments",
    "5a": "CCC loans reported under election",
    "6b": "Crop insurance proceeds and federal crop disaster payments",
    "7": "Custom hire (machine work) income",
    "8": "Other income, including fuel tax credit or refund",
    "9": "Gross income",
    "10": "Car and truck expenses",
    "11": "Chemicals",
    "12": "Conservation expenses",
    "13": "Custom hire (machine work)",
    "15": "Employee benefit programs",
    "16": "Feed",
    "17": "Fertilizers and lime",
    "18": "Freight and trucking",
    "19": "Gasoline, fuel, and oil",
    "20": "Insurance (other than health)",
    "21a": "Interest: mortgage (paid to banks, etc.)",
    "21b": "Interest: vehicle loan",
    "21c": "Interest: other",
    "22": "Labor hired",
    "23": "Pension and profit-sharing plans",
    "24a": "Rent or lease: vehicles, machinery, equipment",
    "24b": "Rent or lease: other (land, animals, etc.)",
    "25": "Repairs and maintenance",
    "26": "Seeds and plants",
    "27": "Storage and warehousing",
    "28": "Supplies",
    "29": "Taxes",
    "30": "Utilities",
    "31": "Veterinary, breeding, and medicine",
    "32": "Other expenses",
    "33": "Total expenses",
    "34": "Net farm profit or (loss)",
}
INCOME_LINES = ("2", "3b", "4b", "5a", "6b", "7", "8")
EXPENSE_LINES = tuple(k for k in LINES if k[:2].isdigit() and 10 <= int(k[:2]) <= 32)


def line_for(tax_key: str, year: int) -> tuple[str, str]:
    """The line number and label for a tax key, as printed on that year's form."""
    if year < 2026 and tax_key in ("21b", "21c"):
        return "21b", "Interest: other"
    return tax_key, LINES[tax_key]


# What each kind of category means:
#   income    Schedule F income            expense  Schedule F expense
#   form4797  sale reported on Form 4797   asset    long-term purchase, for depreciation
#   resale    bought to resell; deducted (line 1b) in the year it is sold
#   neutral   not income or expense        review   not decided yet; left out of tax totals
EXPENSE_KINDS = ("expense", "asset", "resale", "neutral", "review")
INCOME_KINDS = ("income", "form4797", "neutral", "review")

# (name, kind, tax key, what it covers)
CATEGORIES = [
    ("animal-sales", "income", "2", "Animals you raised, and their meat"),
    ("egg-sales", "income", "2", "Eggs"),
    ("milk-sales", "income", "2", "Milk and dairy"),
    ("crop-sales", "income", "2", "Produce, hay, plants, honey"),
    ("product-sales", "income", "2", "Other products you raised"),
    ("resale-sales", "income", "1a", "Animals or items you bought to resell (needs basis=)"),
    ("coop-distributions", "income", "3b", "Cooperative distributions (Form 1099-PATR)"),
    ("program-payments", "income", "4b", "Agricultural program payments"),
    ("ccc-loans", "income", "5a", "CCC loans reported under election"),
    ("crop-insurance-income", "income", "6b", "Crop insurance and disaster payments"),
    ("custom-work-income", "income", "7", "Machine work you did for others"),
    ("other-income", "income", "8", "Other farm income, fuel tax credits, prizes"),
    ("breeding-stock-sales", "form4797", "4797", "Breeding, dairy, draft or sport animals sold"),
    ("equipment-sales", "form4797", "4797", "Equipment sold"),
    ("vehicle", "expense", "10", "Car and truck costs (log miles instead for standard mileage)"),
    ("chemicals", "expense", "11", "Weed and pest control"),
    ("conservation", "expense", "12", "Soil and water conservation"),
    ("custom-hire", "expense", "13", "Machine work you paid for"),
    ("employee-benefits", "expense", "15", "Employee benefit programs"),
    ("feed", "expense", "16", "Feed, hay, minerals"),
    ("fertilizer", "expense", "17", "Fertilizer, lime, compost"),
    ("freight", "expense", "18", "Freight and trucking"),
    ("fuel", "expense", "19", "Gas, diesel and oil for farm machines"),
    ("insurance", "expense", "20", "Farm insurance, not health"),
    ("interest-mortgage", "expense", "21a", "Farm mortgage interest paid to a bank"),
    ("interest-vehicle", "expense", "21b", "Farm share of vehicle loan interest"),
    ("interest-other", "expense", "21c", "Other farm interest"),
    ("labor", "expense", "22", "Hired labor (not family draws)"),
    ("pension", "expense", "23", "Employee pension plans"),
    ("rent-equipment", "expense", "24a", "Rented vehicles, machinery, equipment"),
    ("rent-land", "expense", "24b", "Rented land, pasture, animals"),
    ("repairs", "expense", "25", "Repairs and maintenance"),
    ("seed", "expense", "26", "Seeds and plants"),
    ("storage", "expense", "27", "Storage and warehousing"),
    ("supplies", "expense", "28", "Bedding, small tools, fencing supplies, jars"),
    ("taxes", "expense", "29", "Farm property and payroll taxes, not income tax"),
    ("utilities", "expense", "30", "Farm share of electric, water, phone"),
    ("vet", "expense", "31", "Vet, breeding fees, medicine"),
    ("processing", "expense", "32", "Butcher and processing fees"),
    ("market-fees", "expense", "32", "Market stall fees and advertising"),
    ("office", "expense", "32", "Office costs, software, bank fees"),
    ("other-expense", "expense", "32", "Other farm expenses"),
    ("equipment", "asset", "4562", "Machines, buildings, fences that last for years"),
    ("breeding-stock", "asset", "4562", "Animals bought for breeding, dairy, draft or sport"),
    ("resale-livestock", "resale", "resale", "Animals or items bought to resell"),
    ("sales-tax", "neutral", "none", "Sales tax collected or sent to the state"),
    ("loan-principal", "neutral", "none", "Loan money received or paid back"),
    ("needs-review", "review", "review", "Not sure yet; ask the accountant"),
]
