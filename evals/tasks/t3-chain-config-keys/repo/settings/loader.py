from settings.keys import normalize_tree
from settings.merge import deep_merge

DEFAULTS = {"http": {"timeout": 10, "max_retries": 3}, "log": {"level": "info"}}


def load(*layers):
    result = normalize_tree(DEFAULTS)
    for layer in layers:
        result = deep_merge(result, normalize_tree(layer))
    return result
