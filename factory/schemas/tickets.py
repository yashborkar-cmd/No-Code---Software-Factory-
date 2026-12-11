"""Tickets, links, comments and board events."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, field_validator

from factory.core.ids import TICKET_KEY_RE
from factory.schemas.common import StrictModel


class TicketType(StrEnum):
    epic = "epic"
    story = "story"
    design = "design"
    task = "task"
    bug = "bug"


class TicketStatus(StrEnum):
    todo = "todo"
    in_progress = "in_progress"
    in_review = "in_review"
    resolved = "resolved"
    closed = "closed"


class TicketMarker(StrEnum):
    blocked = "blocked"
    escalated = "escalated"
    parked = "parked"
    unsafe = "unsafe"
    unverified = "unverified"


class LedgerState(StrEnum):
    pending = "pending"
    ready = "ready"
    running = "running"
    task_check = "task_check"
    retry_queued = "retry_queued"
    merge_queue = "merge_queue"
    done = "done"
    parked = "parked"


def _ticket_key(value: str | None) -> str | None:
    if value is not None and not TICKET_KEY_RE.match(value):
        raise ValueError(f"invalid ticket key {value!r}")
    return value


class Ticket(StrictModel):
    key: str
    project_id: str
    epic_key: str | None
    type: TicketType
    title: str
    description: str
    status: TicketStatus
    ledger_state: LedgerState | None
    priority: int
    assignee: str
    criteria_ids: list[str]
    attempts: int
    tokens_in: int
    tokens_out: int
    cost_usd: float | None
    markers: list[TicketMarker]
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @field_validator("key", "epic_key")
    @classmethod
    def _check_keys(cls, value: str | None) -> str | None:
        return _ticket_key(value)


class TicketLink(StrictModel):
    from_key: str
    to_key: str
    kind: Literal["blocks", "caused_by", "relates"]

    @field_validator("from_key", "to_key")
    @classmethod
    def _check_keys(cls, value: str) -> str:
        return _ticket_key(value)


class Comment(StrictModel):
    id: str
    ticket_key: str
    author: str
    body: str
    created_at: AwareDatetime


class TicketEvent(StrictModel):
    id: int
    project_id: str
    ticket_key: str | None
    kind: str
    data: dict
    actor: str
    created_at: AwareDatetime
