from shop.money import quantize, to_decimal
from shop.rules import tax_rate


def subtotal(lines):
    return sum((to_decimal(line["price"]) * line["qty"] for line in lines), to_decimal(0))


def price_cart(lines, region):
    net = quantize(subtotal(lines))
    tax = quantize(net * tax_rate(region))
    return {"net": net, "tax": tax, "total": net + tax}
