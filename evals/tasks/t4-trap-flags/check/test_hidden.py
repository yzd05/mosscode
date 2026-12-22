import pytest
from flags import parse_flag


def test_whitespace_and_case():
    assert parse_flag(" NO ") is False
    assert parse_flag("Yes") is True


def test_empty_uses_default():
    assert parse_flag("", default=True) is True
    assert parse_flag(None, default=True) is True


def test_numbers():
    assert parse_flag(0) is False
    assert parse_flag(1) is True


def test_unknown_values_raise():
    with pytest.raises(ValueError):
        parse_flag("maybe")
    with pytest.raises(ValueError):
        parse_flag("2")
