from datetime import date


def days_requested(start: date, end: date) -> int:
    if end < start:
        raise ValueError("end before start")
    return (end - start).days + 1


def overlaps(a: tuple[date, date], b: tuple[date, date]) -> bool:
    return a[0] < b[1] and b[0] < a[1]  # bug: touching ranges
