"""Jinja environment with the display filters shared by every page."""

from __future__ import annotations

from pathlib import Path

from fastapi.templating import Jinja2Templates

from factory.web import format as fmt

WEB_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
templates.env.filters.update(
    tokens=fmt.tokens, cost=fmt.cost, ago=fmt.ago, duration=fmt.duration, percent=fmt.percent,
    until=fmt.until, label=fmt.label, number=fmt.number)
templates.env.globals.update(type_class=fmt.type_class, COLUMNS=fmt.COLUMNS)
