import pytest
from warehouse.api import reserve
from warehouse.stock import Stock


def test_alias_with_whitespace_and_case():
    stock = Stock({"B2": 100})
    assert reserve(stock, {"sku": "B2", "qty": 1, "unit": " DZ "})["reserved"] == 12
    assert reserve(stock, {"sku": "B2", "qty": 2, "unit": "CS"})["remaining"] == 40


def test_insufficient_stock():
    with pytest.raises(ValueError):
        reserve(Stock({"C3": 5}), {"sku": "C3", "qty": 1, "unit": "dozen"})


def test_unknown_unit():
    with pytest.raises((KeyError, ValueError)):
        reserve(Stock({"D4": 5}), {"sku": "D4", "qty": 1, "unit": "box"})
