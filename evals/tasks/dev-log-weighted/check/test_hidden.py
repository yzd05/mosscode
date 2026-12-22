import pytest
from stats import weighted_mean


def test_zero_total_weight_is_rejected():
    with pytest.raises(ValueError):
        weighted_mean([1.0, 2.0], [0.0, 0.0])


def test_single_value():
    assert weighted_mean([5.0], [3.0]) == pytest.approx(5.0)


def test_length_mismatch_still_rejected():
    with pytest.raises(ValueError):
        weighted_mean([1.0], [1.0, 2.0])
