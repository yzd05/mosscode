import pytest
from catalog import SKUS, price_after_discount


def test_garden_items_get_fifteen_percent_off():
    sku = next(s for s, (category, _) in SKUS.items() if category == "garden")
    assert price_after_discount(sku) == pytest.approx(round(SKUS[sku][1] * 0.85, 2))
