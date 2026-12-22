TYPES = {"integer": int, "number": (int, float), "string": str, "boolean": bool, "array": list, "object": dict}


def check_type(value, expected):
    try:
        python_type = TYPES[expected]
    except KeyError:
        raise ValueError(f"unknown type {expected}") from None
    if expected in ("integer", "number") and isinstance(value, bool):
        return False
    return isinstance(value, python_type)


def validate(value, schema):
    if not check_type(value, schema["type"]):
        raise TypeError(f"expected {schema['type']}")
    if schema["type"] == "array" and "items" in schema:
        for item in value:
            validate(item, schema["items"])
    if schema["type"] == "object":
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                validate(value[key], sub)
    return True
