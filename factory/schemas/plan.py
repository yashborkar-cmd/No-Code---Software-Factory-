"""Implementation plan contracts."""

from __future__ import annotations

from typing import Literal

from factory.schemas.common import StrictModel


class DevTask(StrictModel):
    id: str
    title: str
    kind: Literal["backend", "frontend", "tests", "migration", "fix"]
    files: list[str]
    interfaces: list[str]
    depends_on: list[str]
    criteria_ids: list[str]
    ticket_key: str | None


class ImplementationPlan(StrictModel):
    tasks: list[DevTask]
