def normalize_key(key):
    return key.strip().lower().replace("-", "_")


def normalize_tree(tree):
    return {
        normalize_key(key): normalize_tree(value) if isinstance(value, dict) else value for key, value in tree.items()
    }
