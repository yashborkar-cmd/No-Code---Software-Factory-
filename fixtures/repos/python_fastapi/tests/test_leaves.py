from datetime import date

from app.services import LeaveService, calculate_balance


def test_working_days():
    assert LeaveService().working_days(date(2026, 1, 5), date(2026, 1, 9)) == 5


def test_balance():
    assert calculate_balance(20, 5) == 15
