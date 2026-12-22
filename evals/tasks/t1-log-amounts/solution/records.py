CURRENCY_SYMBOLS = "$€£"


def _clean(value):
    return value.strip().strip('"').strip()


def coerce_amount(raw):
    value = _clean(raw)
    for symbol in CURRENCY_SYMBOLS:
        value = value.replace(symbol, "")
    value = value.replace(",", "").strip()
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = value[1:-1]
    amount = float(value)
    return round(-amount if negative else amount, 2)


def parse_line(line):
    name, amount, currency = line.split(";")
    return {"name": _clean(name).title(), "amount": coerce_amount(amount), "currency": _clean(currency).upper()}


def parse(text):
    return [parse_line(line) for line in text.splitlines() if line.strip()]
