"""Benchmark validation for bug-fix-python: fails on the seeded bug, passes once fixed.
Copied into the finished project and run by the sandbox when the runner uses Docker."""

from app.services import calculate_balance


def test_balance_never_goes_below_zero():
    assert calculate_balance(20, 25) == 0


def test_balance_still_counts_down():
    assert calculate_balance(20, 5) == 15
