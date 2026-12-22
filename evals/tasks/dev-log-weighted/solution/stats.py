def weighted_mean(values, weights):
    if len(values) != len(weights):
        raise ValueError("length mismatch")
    if not values:
        raise ValueError("empty input")
    total_weight = sum(weights)
    if total_weight == 0:
        raise ValueError("total weight is zero")
    return sum(v * w for v, w in zip(values, weights)) / total_weight
