def weighted_mean(values, weights):
    if len(values) != len(weights):
        raise ValueError("length mismatch")
    if not values:
        raise ValueError("empty input")
    total = sum(v * w for v, w in zip(values, weights))
    return total / len(weights)
