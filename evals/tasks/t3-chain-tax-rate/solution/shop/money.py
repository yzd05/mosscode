from decimal import ROUND_HALF_UP, Decimal


def to_decimal(value):
    return Decimal(str(value))


def parse_rate(raw):
    text = str(raw).strip()
    if text.endswith("%"):
        return Decimal(text[:-1].strip()) / 100
    return Decimal(text)


def quantize(amount):
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
