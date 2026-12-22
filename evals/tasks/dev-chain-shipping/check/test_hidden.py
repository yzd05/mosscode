import pytest
from ship.api import quote


def test_padded_lowercase_postcode():
    assert quote({"postcode": " eh1 1yz ", "weight": 1})["shipping"] == 8.2


def test_canonical_postcode_still_works():
    assert quote({"postcode": "M11AE", "weight": 0.5})["shipping"] == 5.85


def test_unknown_postcode_is_rejected():
    with pytest.raises(KeyError):
        quote({"postcode": "ZZ9 9ZZ", "weight": 1})
