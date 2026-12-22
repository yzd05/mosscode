import pytest
from records import parse_line


def case(i):
    amount = round(i * 13.37, 2)
    if i % 3 == 0:
        return f"vendor {i}; ({amount:,.2f}); usd", -amount
    return f"vendor {i}; ${amount:,.2f}; usd", amount


CASES = [case(i) for i in range(1, 211)]


@pytest.mark.parametrize(("line", "expected"), CASES)
def test_parse_line_amount(line, expected):
    record = parse_line(line)
    assert record["currency"] == "USD"
    assert record["amount"] == pytest.approx(expected)
