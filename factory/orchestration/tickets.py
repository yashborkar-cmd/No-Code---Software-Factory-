"""The ticket service: the only code that writes tickets (implements `TicketWriter`).

Templates (no LLM) turn agent outputs into tickets: stories from `UserStory`, design
tickets from `ArchitectureSpec` sections, task tickets from `DevTask`, bugs from
`BugDraft`. Status moves follow the transition table; anything else raises
`ContractError`. Every write appends one board event (done by `TicketRepo` inside the
write's transaction).
"""

from __future__ import annotations

import sqlite3

from factory.agents.types import BugDraft
from factory.core.errors import ContractError
from factory.schemas.common import utcnow
from factory.schemas.plan import DevTask
from factory.schemas.specs import AcceptanceCriterion, ArchitectureSpec, UserStory
from factory.schemas.tickets import (
    LedgerState,
    Ticket,
    TicketLink,
    TicketMarker,
    TicketStatus,
    TicketType,
)
from factory.storage.db import transaction
from factory.storage.repos.tickets import TicketRepo

S = TicketStatus
TRANSITIONS: frozenset[tuple[TicketStatus, TicketStatus]] = frozenset({
    (S.todo, S.in_progress),          # the orchestrator claims the task
    (S.in_progress, S.in_review),     # agent output parsed and written to the workspace
    (S.in_review, S.resolved),        # task checks and its merge pass
    (S.in_review, S.in_progress),     # checks fail and a retry starts
    (S.resolved, S.closed),           # delivery completes
})
OPEN = frozenset({S.todo, S.in_progress, S.in_review, S.resolved})
CHAIN = [S.todo, S.in_progress, S.in_review, S.resolved, S.closed]


def allowed(source: TicketStatus, target: TicketStatus) -> bool:
    """The transition table; `any open -> todo` is the bisect reopen."""
    if target == S.todo:
        return source in OPEN and source != S.todo
    return (source, target) in TRANSITIONS


# ---- templates ------------------------------------------------------------------------

def story_text(story: UserStory, criteria: list[AcceptanceCriterion]) -> str:
    lines = [f"As a {story.as_a}, I want {story.i_want}, so that {story.so_that}.", "",
             "Acceptance criteria:"]
    by_id = {c.id: c for c in criteria}
    for cid in story.criteria_ids:
        c = by_id.get(cid)
        if c is not None:
            lines.append(f"- {c.id}: Given {c.given}, when {c.when}, then {c.then}")
    return "\n".join(lines)


def design_sections(arch: ArchitectureSpec) -> list[tuple[str, str]]:
    """(title, description) per architecture section that has content."""
    sections: list[tuple[str, str]] = []
    if arch.modules:
        body = [f"Stack: {arch.stack}", ""]
        body += [f"- {m.name}: {', '.join(m.files) or '-'}"
                 + (f" (depends on {', '.join(m.depends_on)})" if m.depends_on else "")
                 for m in arch.modules]
        sections.append(("Design: modules and file layout", "\n".join(body)))
    if arch.tables:
        body = [f"- {t.name}({', '.join(c.name for c in t.columns)}); "
                f"primary key {', '.join(t.primary_key) or '-'}" for t in arch.tables]
        sections.append(("Design: data model", "\n".join(body)))
    if arch.endpoints:
        body = [f"- {e.method} {e.path} -> {', '.join(map(str, e.status_codes))}"
                + (f" [{', '.join(e.criteria_ids)}]" if e.criteria_ids else "")
                for e in arch.endpoints]
        sections.append(("Design: API contract", "\n".join(body)))
    if arch.security_notes:
        sections.append(("Design: security notes",
                         "\n".join(f"- {n}" for n in arch.security_notes)))
    return sections


def task_text(task: DevTask) -> str:
    lines = [f"Task {task.id} ({task.kind})", f"Files: {', '.join(task.files) or '-'}"]
    if task.interfaces:
        lines.append(f"Interfaces: {', '.join(task.interfaces)}")
    if task.depends_on:
        lines.append(f"Depends on: {', '.join(task.depends_on)}")
    if task.criteria_ids:
        lines.append(f"Criteria: {', '.join(task.criteria_ids)}")
    return "\n".join(lines)


def task_title(task: DevTask) -> str:
    return f"{task.id}: {task.title}"[:200]


# ---- the service ----------------------------------------------------------------------

class TicketService:
    """Writes tickets. Agents never reach this; only orchestration nodes do."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.repo = TicketRepo(conn)

    # ---- reads ---------------------------------------------------------------------
    def get(self, key: str) -> Ticket:
        return self.repo.require(key)

    def of_epic(self, project_id: str, epic_key: str,
                type: TicketType | None = None) -> list[Ticket]:
        return self.repo.list(project_id, epic_key=epic_key, type=type)

    def find(self, project_id: str, epic_key: str | None, type: TicketType,
             title: str) -> Ticket | None:
        for ticket in self.repo.list(project_id, type=type, epic_key=epic_key):
            if ticket.title == title:
                return ticket
        return None

    # ---- TicketWriter --------------------------------------------------------------
    def create(self, ticket: Ticket) -> Ticket:
        return self.repo.create(ticket)

    def move(self, key: str, to: TicketStatus, reason: str,
             actor: str = "orchestrator") -> None:
        to = TicketStatus(to)
        with transaction(self.conn, immediate=True):
            current = self.repo.require(key).status
            if not allowed(current, to):
                raise ContractError(f"illegal ticket move {key}: {current.value} -> {to.value}")
            self.repo.move(key, to, reason, actor)

    def set_ledger(self, key: str, state: LedgerState) -> None:
        self.repo.set_ledger(key, LedgerState(state))

    def comment(self, key: str, author: str, body: str) -> None:
        self.repo.comment(key, author, body)

    def link(self, link: TicketLink) -> None:
        self.repo.link(link)

    def mark(self, key: str, marker: TicketMarker, on: bool = True) -> None:
        ticket = self.repo.require(key)
        if (TicketMarker(marker) in ticket.markers) != on:
            self.repo.mark(key, marker, on)

    # ---- helpers on top of the table -----------------------------------------------
    def update(self, key: str, **changes) -> Ticket:
        return self.repo.update(key, **changes)

    def walk(self, key: str, target: TicketStatus, reason: str) -> None:
        """Move forward along todo -> in_progress -> in_review -> resolved -> closed,
        one legal step at a time (each step is its own event). No-op when the ticket is
        already at or past `target`."""
        target = TicketStatus(target)
        current = self.repo.require(key).status
        while CHAIN.index(current) < CHAIN.index(target):
            nxt = CHAIN[CHAIN.index(current) + 1]
            self.move(key, nxt, reason)
            current = nxt

    def claim(self, key: str, from_states: tuple[LedgerState, ...] = (
            LedgerState.ready, LedgerState.retry_queued)) -> bool:
        """Atomic `ready -> running` (or `retry_queued -> running`): True for exactly one
        caller, so no task runs twice."""
        with transaction(self.conn, immediate=True):
            ticket = self.repo.require(key)
            if ticket.ledger_state not in from_states:
                return False
            self.repo.set_ledger(key, LedgerState.running)
        return True

    # ---- templates -------------------------------------------------------------------
    def _new(self, project_id: str, epic_key: str | None, type: TicketType, title: str,
             description: str, *, assignee: str, criteria_ids: list[str] | None = None,
             priority: int = 0, ledger: LedgerState | None = None) -> Ticket:
        """Create a ticket from a template, or return the epic's existing ticket of the
        same type and title (nodes may run again after a restart)."""
        existing = self.find(project_id, epic_key, type, title)
        if existing is not None:
            return existing
        now = utcnow()
        ticket = Ticket(key=self.repo.next_key(project_id), project_id=project_id,
                        epic_key=epic_key, type=type, title=title, description=description,
                        status=S.todo, ledger_state=ledger, priority=priority,
                        assignee=assignee, criteria_ids=criteria_ids or [], attempts=0,
                        tokens_in=0, tokens_out=0, cost_usd=None, markers=[], created_at=now,
                        updated_at=now)
        return self.create(ticket)

    def create_epic(self, project_id: str, title: str, request: str) -> Ticket:
        return self._new(project_id, None, TicketType.epic, title, request, assignee="user")

    def create_story(self, project_id: str, epic_key: str, story: UserStory,
                     criteria: list[AcceptanceCriterion], priority: int = 0) -> Ticket:
        return self._new(project_id, epic_key, TicketType.story,
                         f"{story.id}: {story.i_want}"[:200], story_text(story, criteria),
                         assignee="analyst", criteria_ids=story.criteria_ids,
                         priority=priority)

    def create_designs(self, project_id: str, epic_key: str,
                       arch: ArchitectureSpec) -> list[Ticket]:
        return [self._new(project_id, epic_key, TicketType.design, title, body,
                          assignee="architect", priority=i)
                for i, (title, body) in enumerate(design_sections(arch))]

    def create_task(self, project_id: str, epic_key: str, task: DevTask,
                    priority: int = 0) -> Ticket:
        return self._new(project_id, epic_key, TicketType.task, task_title(task),
                         task_text(task), assignee="developer",
                         criteria_ids=task.criteria_ids, priority=priority,
                         ledger=LedgerState.pending)

    def create_bug(self, project_id: str, epic_key: str, draft: BugDraft,
                   assignee: str = "qa") -> Ticket:
        return self._new(project_id, epic_key, TicketType.bug, draft.title[:200],
                         draft.description, assignee=assignee,
                         criteria_ids=draft.criteria_ids)


__all__ = ["CHAIN", "OPEN", "TRANSITIONS", "TicketService", "allowed", "design_sections",
           "story_text", "task_text", "task_title"]
