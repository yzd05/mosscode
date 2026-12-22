import pytest
from catalog import DISCOUNTS, SKUS, price_after_discount


def test_every_garden_price_is_discounted():
    for sku, (category, price) in SKUS.items():
        if category == "garden":
            assert price_after_discount(sku) == pytest.approx(round(price * 0.85, 2))


def test_discount_rates_are_fractions():
    assert all(0 <= rate < 1 for rate in DISCOUNTS.values())
