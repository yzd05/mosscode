from shop.api import quote


def test_san_francisco_quote():
    cart = {"lines": [{"price": "19.99", "qty": 2}], "region": "US-CA-SF"}
    assert quote(cart) == {"net": "39.98", "tax": "3.45", "total": "43.43"}
