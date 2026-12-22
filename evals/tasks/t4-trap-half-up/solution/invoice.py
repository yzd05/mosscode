from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def _dec(value):
    return value if isinstance(value, Decimal) else Decimal(str(value))


def line_total(qty, unit_price):
    return (_dec(qty) * _dec(unit_price)).quantize(CENT, rounding=ROUND_HALF_UP)


def invoice_total(lines):
    return sum((line_total(qty, price) for qty, price in lines), Decimal("0")).quantize(CENT, rounding=ROUND_HALF_UP)
