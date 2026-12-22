BASE_FACTORS = {"each": 1, "dozen": 12, "case": 24, "pallet": 960}
ALIASES = {"ea": "each", "pc": "each", "dz": "dozen", "doz": "dozen", "cs": "case", "plt": "pallet"}


def canonical(unit):
    key = unit.strip().lower()
    return ALIASES.get(key, key)


def to_base(qty, unit):
    if qty <= 0:
        raise ValueError("quantity must be positive")
    return qty * BASE_FACTORS[canonical(unit)]
