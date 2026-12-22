from shop.money import parse_rate

REGION_RATES = {"US-OR": "0", "US-NY": "0.08875", "US-TX": "0.0625", "US-CA-SF": "8.625%", "US-WA-SEA": "10.35 %"}


def tax_rate(region):
    try:
        raw = REGION_RATES[region]
    except KeyError:
        raise ValueError(f"unknown region {region}") from None
    return parse_rate(raw)
