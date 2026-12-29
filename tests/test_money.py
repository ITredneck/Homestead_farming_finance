import random
from decimal import Decimal

import pytest

from homestead_finance import FarmError
from homestead_finance.money import dollars, parse_cents, parse_milli, quantity, split


@pytest.mark.parametrize(
    ("text", "cents"),
    [("84.50", 8450), ("$1,234.5", 123450), ("-3", -300), (".05", 5), ("0.1", 10)],
)
def test_amounts(text, cents):
    assert parse_cents(text) == cents


@pytest.mark.parametrize("text", ["", "$", "1.234", "12,34", "1e3", "abc", "-", "1 2", "٣"])
def test_bad_amounts(text):
    with pytest.raises(FarmError):
        parse_cents(text)


def test_dollars_and_quantities():
    assert dollars(-123456) == "-1,234.56"
    assert dollars(-5) == "-0.05"
    assert parse_milli("2.5") == 2500
    assert quantity(2500) == "2.5"
    assert quantity(100_000) == "100"


def test_splits_always_add_up():
    rng = random.Random(7)
    for _ in range(3000):
        total = rng.randint(-100_000, 100_000)
        weights = [Decimal(rng.randint(1, 9999)) / 100 for _ in range(rng.randint(1, 12))]
        parts = split(total, weights)
        assert sum(parts) == total
        for part, weight in zip(parts, weights, strict=True):
            assert abs(part - total * weight / sum(weights)) < 1


def test_even_split_gives_extra_cents_to_the_first():
    assert split(100, [1, 1, 1]) == [34, 33, 33]
    assert split(-100, [1, 1, 1]) == [-34, -33, -33]
