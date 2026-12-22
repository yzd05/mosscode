import pytest
from records import coerce_amount, parse


def test_leading_minus_still_works():
    assert coerce_amount("-12.50") == pytest.approx(-12.5)


def test_quoted_currency_in_parentheses():
    assert coerce_amount('"$(1,000.00)"') == pytest.approx(-1000.0)
    assert coerce_amount("€(3.10)") == pytest.approx(-3.1)


def test_parse_many_lines():
    rows = parse("a; (2.00); eur\n\nb; £4.25; gbp\n")
    assert [r["amount"] for r in rows] == [pytest.approx(-2.0), pytest.approx(4.25)]
    assert [r["name"] for r in rows] == ["A", "B"]
