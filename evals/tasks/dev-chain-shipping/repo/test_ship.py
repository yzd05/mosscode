from ship.api import quote


def test_quote_accepts_formatted_postcode():
    assert quote({"postcode": "sw1a 1aa", "weight": 2})["shipping"] == 6.9
