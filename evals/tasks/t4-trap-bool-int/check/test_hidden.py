from enum import IntEnum

import pytest
from schema import validate


class Level(IntEnum):
    LOW = 1


def test_bool_is_not_a_number():
    with pytest.raises(TypeError):
        validate(False, {"type": "number"})


def test_bool_inside_array():
    with pytest.raises(TypeError):
        validate([1, 2, True], {"type": "array", "items": {"type": "integer"}})


def test_nested_property():
    with pytest.raises(TypeError):
        validate({"count": True}, {"type": "object", "properties": {"count": {"type": "integer"}}})


def test_int_enum_is_still_an_integer():
    assert validate(Level.LOW, {"type": "integer"})


def test_boolean_type_accepts_bool():
    assert validate(True, {"type": "boolean"})
    assert validate(2.5, {"type": "number"})
