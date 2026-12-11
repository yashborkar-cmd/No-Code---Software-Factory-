"""Display helpers. Unknown values are shown as "unknown", never as zero."""

from __future__ import annotations

from datetime import datetime

from factory.schemas.common import utcnow

COLUMNS: list[tuple[str, str]] = [
    ("todo", "To do"), ("in_progress", "In progress"), ("in_review", "In review"),
    ("resolved", "Resolved"), ("closed", "Closed")]

TYPE_CLASSES = {"story": "violet", "task": "blue", "bug": "red", "design": "aqua",
                "epic": "orange"}


def type_class(ticket_type: str) -> str:
    return TYPE_CLASSES.get(str(getattr(ticket_type, "value", ticket_type)), "grey")


def number(value: int | float | None) -> str:
    return "unknown" if value is None else f"{value:,}"


def tokens(value: int | None) -> str:
    return "unknown" if value is None else f"{value:,}"


def cost(value: float | None) -> str:
    """Unknown cost is "unknown"; only a real, known amount is shown as money."""
    return "unknown" if value is None else f"${value:.4f}"


def percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "n/a"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def ago(moment: datetime | None) -> str:
    if moment is None:
        return "never"
    delta = (utcnow() - moment).total_seconds()
    if delta < 0:
        return "just now"
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400:
        return f"{int(delta // 3600)} h ago"
    return f"{int(delta // 86400)} d ago"


def until(moment: datetime | None) -> str:
    if moment is None:
        return "n/a"
    delta = (moment - utcnow()).total_seconds()
    if delta <= 0:
        return "expired"
    return "in " + duration(delta)


def label(value: object) -> str:
    text = str(getattr(value, "value", value)).replace("_", " ")
    return text[:1].upper() + text[1:]
