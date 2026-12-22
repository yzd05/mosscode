BRACKETS = [(0, 0.0), (10000, 0.1), (40000, 0.2), (90000, 0.3)]


def marginal_rate(income):
    rate = 0.0
    for floor, bracket_rate in BRACKETS:
        if income > floor:
            rate = bracket_rate
    return rate


def tax_due(income):
    if income < 0:
        raise ValueError("income must be non-negative")
    total = 0.0
    for index, (floor, rate) in enumerate(BRACKETS):
        if income <= floor:
            break
        ceiling = BRACKETS[index + 1][0] if index + 1 < len(BRACKETS) else None
        top = income if ceiling is None else min(income, ceiling)
        total += round((top - floor) * rate)
    return round(total, 2)
