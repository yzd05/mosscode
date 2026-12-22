from datetime import date

from workdays import business_days


def test_holidays_are_skipped():
    assert business_days(date(2026, 12, 18), date(2026, 12, 28)) == 6
    assert business_days(date(2026, 12, 18), date(2026, 12, 28), {date(2026, 12, 25)}) == 5


def test_reversed_range_is_empty():
    assert business_days(date(2026, 3, 9), date(2026, 3, 2)) == 0


def test_weekend_only_range():
    assert business_days(date(2026, 12, 19), date(2026, 12, 21)) == 0
