TRUE_WORDS = {"1", "true", "yes", "on"}
FALSE_WORDS = {"0", "false", "no", "off"}


def parse_flag(raw, default=False):
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return bool(raw)
