from datetime import date

import pytest

from app.leave import days_requested, overlaps


def test_ac_1_days_requested_counts_both_ends():
    assert days_requested(date(2026, 1, 5), date(2026, 1, 9)) == 5


def test_ac_1_end_before_start_is_rejected():
    with pytest.raises(ValueError):
        days_requested(date(2026, 1, 9), date(2026, 1, 5))


def test_ac_2_overlapping_leaves_are_detected():
    assert overlaps((date(2026, 1, 5), date(2026, 1, 9)), (date(2026, 1, 9), date(2026, 1, 12)))
