from warehouse.api import reserve
from warehouse.stock import Stock


def test_reserve_one_case():
    stock = Stock({"A1": 100})
    assert reserve(stock, {"sku": "A1", "qty": 1, "unit": "Case"}) == {"sku": "A1", "reserved": 24, "remaining": 76}
