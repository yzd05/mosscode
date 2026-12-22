from decimal import Decimal

from invoice import line_total


def test_half_cent_rounds_up():
    assert line_total(1, 2.675) == Decimal("2.68")


def test_string_inputs():
    assert line_total("3", "0.125") == Decimal("0.38")
