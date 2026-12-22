def reserve(stock, sku, qty, unit):
    taken = stock.take(sku, qty, unit)
    return {"sku": sku, "reserved": taken, "remaining": stock.available(sku)}
