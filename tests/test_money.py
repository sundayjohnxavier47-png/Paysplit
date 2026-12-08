from decimal import Decimal

from services.money import naira, plain_naira, parse_decimal


def test_naira_formats_kobo_as_naira():
    assert naira(60_000_000) == "₦600,000.00"
    assert naira(5) == "₦0.05"


def test_plain_naira_has_no_symbol():
    assert plain_naira(10_000_000) == "100000.00"


def test_parse_decimal_accepts_numbers_and_rejects_junk():
    assert parse_decimal("12.50") == Decimal("12.50")
    assert parse_decimal("abc") is None
    assert parse_decimal("") is None
    assert parse_decimal(None) is None
    assert parse_decimal("NaN") is None
    assert parse_decimal("Infinity") is None