from orders import handle_partial_refund, line_total


def order():
    return {"status": "new", "lines": [{"sku": "A", "price": 20.0, "qty": 3, "discount_pct": 25}]}


def test_partial_refund_respects_discount():
    current = order()
    assert line_total(current["lines"][0]) == 45.0
    assert handle_partial_refund(current, "A", 1) == 15.0
