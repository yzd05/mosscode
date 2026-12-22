import pytest
from tax import marginal_rate, tax_due


def test_bracket_edges():
    assert tax_due(10000) == 0.0
    assert tax_due(40000) == pytest.approx(3000.0)
    assert tax_due(90000) == pytest.approx(13000.0)


def test_cents_are_kept():
    assert tax_due(10000.55) == pytest.approx(0.055, abs=0.006)
    assert tax_due(123456.78) == pytest.approx(23037.03, abs=0.006)


def test_marginal_rate_unchanged():
    assert marginal_rate(40000) == 0.1
    assert marginal_rate(40000.01) == 0.2
