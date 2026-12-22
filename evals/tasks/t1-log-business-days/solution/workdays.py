from datetime import timedelta


def is_workday(day, holidays=frozenset()):
    return day.weekday() < 5 and day not in holidays


def business_days(start, end, holidays=frozenset()):
    if end <= start:
        return 0
    count = 0
    day = start
    while day < end:
        if is_workday(day, holidays):
            count += 1
        day += timedelta(days=1)
    return count
