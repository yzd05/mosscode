import pytest
from units import convert, psi_to_kpa


def test_psi_to_kpa_through_convert():
    assert convert("psi", "kpa", 1) == pytest.approx(6.894757293168)


def test_convert_agrees_with_named_function():
    assert convert("PSI", "kPa", 32) == pytest.approx(psi_to_kpa(32))
