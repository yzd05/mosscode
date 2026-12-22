import pytest
from shop.api import quote


def test_percent_with_space():
    cart = {"lines": [{"price": "19.99", "qty": 2}], "region": "US-WA-SEA"}
    assert quote(cart) == {"net": "39.98", "tax": "4.14", "total": "44.12"}


def test_plain_fraction_still_works():
    cart = {"lines": [{"price": "10.00", "qty": 3}], "region": "US-NY"}
    assert quote(cart) == {"net": "30.00", "tax": "2.66", "total": "32.66"}


def test_unknown_region():
    with pytest.raises(ValueError):
        quote({"lines": [], "region": "US-XX"})
