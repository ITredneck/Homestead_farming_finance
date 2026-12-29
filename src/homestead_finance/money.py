"""Exact money and quantity handling. Money is integer cents, quantities integer thousandths."""

import re
from collections.abc import Sequence
from decimal import Decimal

from . import FarmError

_MONEY = re.compile(r"^(-?)\$?((?:\d{1,3}(?:,\d{3})+|\d+)?)(?:\.(\d{1,2}))?$", re.ASCII)
_QTY = re.compile(r"^\d+(?:\.\d{1,3})?$|^\.\d{1,3}$", re.ASCII)


def parse_cents(text: str) -> int:
    match = _MONEY.match(text.strip())
    if not match or not (match[2] or match[3]):
        raise FarmError(f"'{text}' is not an amount. Write it like 84.50")
    cents = int((match[2] or "0").replace(",", "")) * 100 + int((match[3] or "0").ljust(2, "0"))
    return -cents if match[1] else cents


def dollars(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def parse_milli(text: str) -> int:
    cleaned = text.strip().replace(",", "")
    if not _QTY.match(cleaned):
        raise FarmError(f"'{text}' is not a quantity. Use a number with up to 3 decimals")
    return int(Decimal(cleaned) * 1000)


def quantity(milli: int) -> str:
    text = f"{milli // 1000:,}.{milli % 1000:03d}"
    return text.rstrip("0").rstrip(".")


def split(total: int, weights: Sequence[Decimal | int]) -> list[int]:
    """Split cents by weight so the parts always add up to the total (largest remainder)."""
    whole = sum(weights)
    if not weights or whole <= 0 or any(w < 0 for w in weights):
        raise FarmError("A split needs positive shares")
    sign, size = (-1, -total) if total < 0 else (1, total)
    exact = [Decimal(size) * Decimal(w) / Decimal(whole) for w in weights]
    parts = [int(e) for e in exact]
    leftover = size - sum(parts)
    by_remainder = sorted(range(len(parts)), key=lambda i: (parts[i] - exact[i], i))
    for i in by_remainder[:leftover]:
        parts[i] += 1
    return [sign * p for p in parts]
