import pytest
from orders import handle_partial_refund


def test_two_refunds_accumulate():
    order = {"status": "new", "lines": [{"sku": "B", "price": 9.99, "qty": 4, "discount_pct": 10}]}
    handle_partial_refund(order, "B", 1)
    handle_partial_refund(order, "B", 2)
    assert order["refunded"] == pytest.approx(26.97)


def test_line_without_discount():
    order = {"status": "new", "lines": [{"sku": "C", "price": 5.0, "qty": 2}]}
    assert handle_partial_refund(order, "C", 2) == 10.0


def test_over_refund_rejected():
    order = {"status": "new", "lines": [{"sku": "D", "price": 1.0, "qty": 1, "refunded_qty": 1}]}
    with pytest.raises(ValueError):
        handle_partial_refund(order, "D", 1)
