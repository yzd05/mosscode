from decimal import Decimal

from invoice import invoice_total, line_total


def test_negative_rounds_away_from_zero():
    assert line_total(-1, 2.675) == Decimal("-2.68")


def test_float_that_looks_exact():
    assert line_total(1, 1.005) == Decimal("1.01")
    assert line_total(3, 0.1) == Decimal("0.30")


def test_invoice_sums_rounded_lines():
    assert invoice_total([(1, "2.675"), (1, "2.675")]) == Decimal("5.36")
