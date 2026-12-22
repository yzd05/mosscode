def line_total(qty, unit_price):
    return round(qty * unit_price, 2)


def invoice_total(lines):
    return round(sum(line_total(qty, price) for qty, price in lines), 2)
