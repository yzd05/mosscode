import pytest
from schema import validate


def test_bool_is_not_an_integer():
    with pytest.raises(TypeError):
        validate(True, {"type": "integer"})


def test_plain_integer_ok():
    assert validate(3, {"type": "integer"})
