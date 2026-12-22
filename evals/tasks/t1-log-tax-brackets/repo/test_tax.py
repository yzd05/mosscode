import pytest
from tax import tax_due


def reference(income):
    edges = [(0, 10000, 0.0), (10000, 40000, 0.1), (40000, 90000, 0.2), (90000, None, 0.3)]
    total = 0.0
    for low, high, rate in edges:
        if income <= low:
            break
        top = income if high is None else min(income, high)
        total += (top - low) * rate
    return round(total, 2)


CASES = [round(1234.57 * k + (k % 7) * 0.13, 2) for k in range(1, 301)]


@pytest.mark.parametrize("income", CASES)
def test_tax_due_matches_reference(income):
    assert tax_due(income) == pytest.approx(reference(income), abs=0.005)
