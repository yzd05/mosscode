from datetime import date, timedelta

import pytest
from workdays import business_days


def reference(start, end):
    return sum(1 for n in range((end - start).days) if (start + timedelta(days=n)).weekday() < 5)


CASES = [(date(2026, 1, 1) + timedelta(days=i), date(2026, 1, 1) + timedelta(days=i + 1 + i % 17)) for i in range(260)]


@pytest.mark.parametrize(("start", "end"), CASES)
def test_business_days_matches_reference(start, end):
    assert business_days(start, end) == reference(start, end)
