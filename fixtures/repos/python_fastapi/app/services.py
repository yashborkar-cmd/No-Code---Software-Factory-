"""Leave rules."""

from datetime import date, timedelta


class LeaveService:
    """Business rules for leave requests."""

    def __init__(self, allowance: int = 20) -> None:
        self.allowance = allowance

    def working_days(self, start: date, end: date) -> int:
        days = 0
        current = start
        while current <= end:
            if current.weekday() < 5:
                days += 1
            current += timedelta(days=1)
        return days

    def can_approve(self, used: int, start: date, end: date) -> bool:
        return used + self.working_days(start, end) <= self.allowance


def calculate_balance(allowance: int, used: int) -> int:
    """Remaining leave days."""
    return allowance - used
