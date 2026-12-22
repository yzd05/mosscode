BASE_FACTORS = {"each": 1, "dozen": 12, "case": 24, "pallet": 960}
ALIASES = {"ea": "each", "pc": "each", "dz": "dozen", "doz": "dozen", "cs": "case", "plt": "pallet"}


def canonical(unit):
    return ALIASES.get(unit, unit)


def to_base(qty, unit):
    if qty <= 0:
        raise ValueError("quantity must be positive")
    return qty * BASE_FACTORS[canonical(unit)]
