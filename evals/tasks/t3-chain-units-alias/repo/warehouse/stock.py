from warehouse.units import to_base


class Stock:
    def __init__(self, levels):
        self.levels = dict(levels)

    def available(self, sku):
        return self.levels.get(sku, 0)

    def take(self, sku, qty, unit):
        needed = to_base(qty, unit)
        if needed > self.available(sku):
            raise ValueError("insufficient stock")
        self.levels[sku] -= needed
        return needed
