import pytest
from stats import weighted_mean

CASES = [([float(i), float(i + 3), float(2 * i + 1)], [1.0 + (i % 4), 2.0, 0.5 + (i % 3)]) for i in range(1, 201)]


@pytest.mark.parametrize(("values", "weights"), CASES)
def test_weighted_mean(values, weights):
    expected = sum(v * w for v, w in zip(values, weights)) / sum(weights)
    assert weighted_mean(values, weights) == pytest.approx(expected)
