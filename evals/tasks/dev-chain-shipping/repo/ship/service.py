from ship.zones import rate_for

PER_KG = 1.2


def shipping_cost(postcode, weight_kg):
    if weight_kg <= 0:
        raise ValueError("weight must be positive")
    return round(rate_for(postcode) + PER_KG * weight_kg, 2)
