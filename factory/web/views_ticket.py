"""View model for the ticket detail page."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from factory.schemas.llm import UsageRecord
from factory.schemas.tickets import Comment, Ticket, TicketEvent
from factory.web.deps import Ctx
from factory.web.usage_view import UsageSummary, summarize

AGENTS = {"classifier", "analyst", "architect", "planner", "developer", "qa", "reviewer"}
FAILURE_RE = re.compile(r"fail|parked|regress|conflict|error|rejected", re.IGNORECASE)


@dataclass
class LinkView:
    relation: str
    key: str
    title: str


@dataclass
class TicketView:
    ticket: Ticket
    project_key: str
    links: list[LinkView] = field(default_factory=list)
    handoff: list[Comment] = field(default_factory=list)
    failures: list[Comment] = field(default_factory=list)
    comments: list[Comment] = field(default_factory=list)
    history: list[tuple[TicketEvent, str]] = field(default_factory=list)
    usage: list[UsageRecord] = field(default_factory=list)
    summary: UsageSummary = field(default_factory=UsageSummary)
    run_id: str | None = None


RELATIONS = {("blocks", True): "blocks", ("blocks", False): "is blocked by",
             ("caused_by", True): "is caused by", ("caused_by", False): "causes",
             ("relates", True): "relates to", ("relates", False): "relates to"}


def describe_event(event: TicketEvent) -> str:
    data = event.data
    if event.kind in ("status_changed", "ledger_changed"):
        extra = f" ({data['reason']})" if data.get("reason") else ""
        return f"{data.get('from') or 'none'} \u2192 {data.get('to') or 'none'}{extra}"
    if event.kind == "created":
        return f"created as {data.get('type', '')}: {data.get('title', '')}"
    if event.kind == "marker_changed":
        return f"marker {data.get('marker')} {'on' if data.get('on') else 'off'}"
    if event.kind == "comment":
        return f"comment by {data.get('author', event.actor)}"
    if event.kind == "linked":
        return f"{data.get('from_key')} {data.get('kind')} {data.get('to_key')}"
    return ", ".join(f"{k}={v}" for k, v in sorted(data.items()) if k != "run_id")[:200]


def build_ticket(ctx: Ctx, key: str) -> TicketView | None:
    ticket = ctx.tickets.get(key)
    if ticket is None:
        return None
    project = ctx.projects.get(ticket.project_id)
    view = TicketView(ticket=ticket, project_key=project.key if project else "")
    for link in ctx.tickets.links(key):
        outgoing = link.from_key == key
        other = link.to_key if outgoing else link.from_key
        other_ticket = ctx.tickets.get(other)
        view.links.append(LinkView(RELATIONS[(link.kind, outgoing)], other,
                                   other_ticket.title if other_ticket else ""))
    for comment in ctx.tickets.comments(key):
        if comment.author in AGENTS | {"orchestrator"} and FAILURE_RE.search(comment.body):
            view.failures.append(comment)
        elif comment.author in AGENTS:
            view.handoff.append(comment)
        else:
            view.comments.append(comment)
    view.history = [(e, describe_event(e)) for e in ctx.events.for_ticket(key)]
    view.usage = ctx.usage.for_ticket(key)
    view.summary = summarize(view.usage)
    view.run_id = view.usage[0].run_id if view.usage else None
    return view
