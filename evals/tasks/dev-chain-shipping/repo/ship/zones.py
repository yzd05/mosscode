from ship.codes import normalize_postcode

ZONES = {"SW1A1AA": "london", "M11AE": "north", "EH11YZ": "scotland", "CF101AA": "wales"}
RATES = {"london": 4.5, "north": 5.25, "scotland": 7.0, "wales": 6.1}


def zone_for(postcode):
    return ZONES[normalize_postcode(postcode)]


def rate_for(postcode):
    return RATES[zone_for(postcode)]
