def normalize_key(key):
    return key.strip().lower().replace("-", "_")


def normalize_tree(tree):
    return {normalize_key(key): value for key, value in tree.items()}
