"""View model for the project board: cards, columns, epic header, Needs you lane."""

from __future__ import annotations

from dataclasses import dataclass, field

from factory.core.ids import parse_ticket_key
from factory.schemas.alerts import Alert
from factory.schemas.project import Project, ProjectProfile
from factory.schemas.runs import Run
from factory.schemas.tickets import Ticket
from factory.web import queries
from factory.web.deps import Ctx
from factory.web.format import COLUMNS, type_class
from factory.web.usage_view import summarize
from factory.web.views_home import onboarding_state


@dataclass
class CardView:
    key: str
    number: int
    type: str
    type_class: str
    title: str
    status: str
    ledger_state: str | None
    assignee: str
    priority: int
    tokens_label: str
    tokens_estimated: bool
    attempts: int
    markers: list[str]
    draggable: bool = False


@dataclass
class BoardView:
    project: Project
    profile: ProjectProfile | None
    onboarding: str
    epics: list[Ticket]
    epic: Ticket | None
    run: Run | None
    columns: list[tuple[str, str, list[CardView]]]
    total: int
    done: int
    alerts: list[Alert]
    masked: dict[str, int]
    reduced_isolation: bool
    last_event_id: int
    live: str                      # "sse" or "poll"
    drag: bool
    cards: dict[str, CardView] = field(default_factory=dict)

    @property
    def masked_total(self) -> int:
        return sum(self.masked.values())

    @property
    def masked_title(self) -> str:
        return ", ".join(f"{kind}: {n}" for kind, n in sorted(self.masked.items()))


def pick_epic(ctx: Ctx, project_id: str,
              requested: str | None) -> tuple[list[Ticket], Ticket | None]:
    epics = ctx.tickets.list(project_id, type="epic")
    by_key = {e.key: e for e in epics}
    if requested and requested in by_key:
        return epics, by_key[requested]
    for run in reversed(ctx.runs.list_for_project(project_id)):
        if run.epic_key in by_key:
            return epics, by_key[run.epic_key]
    latest = max(epics, key=lambda e: parse_ticket_key(e.key)[1], default=None)
    return epics, latest


def card_for(ticket: Ticket, usage_by_key: dict, draggable: bool = False) -> CardView:
    records = usage_by_key.get(ticket.key)
    if records:
        summary = summarize(records)
        label, estimated = summary.tokens_display, summary.estimated
    else:
        total = ticket.tokens_in + ticket.tokens_out
        label, estimated = (f"{total:,}" if total else "none"), False
    return CardView(
        key=ticket.key, number=parse_ticket_key(ticket.key)[1], type=ticket.type.value,
        type_class=type_class(ticket.type), title=ticket.title, status=ticket.status.value,
        ledger_state=ticket.ledger_state.value if ticket.ledger_state else None,
        assignee=ticket.assignee, priority=ticket.priority, tokens_label=label,
        tokens_estimated=estimated, attempts=ticket.attempts,
        markers=[m.value for m in ticket.markers],
        draggable=draggable and ticket.status.value == "todo" and ticket.type.value != "epic")


def usage_by_ticket(ctx: Ctx, project_id: str) -> dict:
    grouped: dict[str, list] = {}
    for run in ctx.runs.list_for_project(project_id):
        for record in ctx.usage.for_run(run.id):
            if record.ticket_key:
                grouped.setdefault(record.ticket_key, []).append(record)
    return grouped


def open_alerts(ctx: Ctx, project_id: str) -> list[Alert]:
    run_ids = {r.id for r in ctx.runs.list_for_project(project_id)}
    return [a for a in ctx.alerts.list_open() if a.run_id in run_ids]


def epic_tickets(ctx: Ctx, project_id: str, epic: Ticket | None) -> list[Ticket]:
    if epic is not None:
        return ctx.tickets.list(project_id, epic_key=epic.key)
    return [t for t in ctx.tickets.list(project_id) if t.type.value != "epic"]


def build_board(ctx: Ctx, project_id: str, requested_epic: str | None = None) -> BoardView | None:
    project = ctx.projects.get(project_id)
    if project is None:
        return None
    epics, epic = pick_epic(ctx, project_id, requested_epic)
    usage = usage_by_ticket(ctx, project_id)
    drag = ctx.features.drag_drop
    tickets = epic_tickets(ctx, project_id, epic)
    cards = {t.key: card_for(t, usage, drag) for t in tickets}
    columns = [(status, name, [cards[t.key] for t in tickets if t.status.value == status])
               for status, name in COLUMNS]
    runs = [r for r in ctx.runs.list_for_project(project_id)
            if epic is None or r.epic_key == epic.key]
    run = runs[-1] if runs else None
    done = sum(1 for t in tickets if t.status.value in ("resolved", "closed"))
    return BoardView(
        project=project, profile=ctx.projects.get_profile(project_id),
        onboarding=onboarding_state(ctx, project_id), epics=epics, epic=epic, run=run,
        columns=columns, total=len(tickets), done=done, alerts=open_alerts(ctx, project_id),
        masked=queries.redaction_counts(ctx.conn, project_id),
        reduced_isolation=queries.reduced_isolation(ctx.conn, project_id),
        last_event_id=ctx.events.latest_id(project_id),
        live="sse" if ctx.features.sse else "poll", drag=drag, cards=cards)
