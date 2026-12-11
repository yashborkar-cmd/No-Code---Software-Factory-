"""View model for the metrics pages (one run, or every run)."""

from __future__ import annotations

from dataclasses import dataclass, field

from factory.schemas.common import AgentName, Route
from factory.schemas.llm import UsageRecord
from factory.schemas.runs import Run, RunStatus
from factory.schemas.common import utcnow
from factory.web.deps import Ctx
from factory.web.usage_view import UsageSummary, summarize


@dataclass
class RunRow:
    run: Run
    summary: UsageSummary
    duration_s: float
    pass_rate: float | None


@dataclass
class MetricsView:
    run: Run | None
    summary: UsageSummary
    per_agent: list[tuple[str, UsageSummary]] = field(default_factory=list)
    per_ticket: list[tuple[str, UsageSummary]] = field(default_factory=list)
    agents_run: list[str] = field(default_factory=list)
    agents_skipped: list[str] | None = None        # None: the route is not known
    duration_s: float | None = None
    pass_rate: float | None = None
    pass_rate_note: str = ""
    runs: list[RunRow] = field(default_factory=list)
    reduced_isolation: bool = False


def run_duration(run: Run) -> float:
    return ((run.finished_at or utcnow()) - run.started_at).total_seconds()


def _group(records: list[UsageRecord], attr: str) -> list[tuple[str, UsageSummary]]:
    groups: dict[str, list[UsageRecord]] = {}
    for record in records:
        value = getattr(record, attr)
        value = getattr(value, "value", value)
        groups.setdefault(value or "(no ticket)", []).append(record)
    return [(name, summarize(rows)) for name, rows in sorted(groups.items())]


def skipped_agents(ctx: Ctx, run: Run) -> list[str] | None:
    """Agents the run's route does not use, from the `classified` event and the policy."""
    for event in ctx.events.for_ticket(run.epic_key):
        if event.kind == "classified" and event.data.get("run_id") in (None, run.id):
            try:
                route = Route(event.data["route"])
            except (KeyError, ValueError):
                return None
            used = set(ctx.policy.routes[route].agents)
            return [a.value for a in AgentName if a not in used]
    return None


def build_metrics(ctx: Ctx, run_id: str | None = None) -> MetricsView | None:
    if run_id is not None:
        run = ctx.runs.get(run_id)
        if run is None:
            return None
        records = ctx.usage.for_run(run_id)
        delivery = ctx.deliveries.get(run_id)
        from factory.web import queries

        return MetricsView(
            run=run, summary=summarize(records), per_agent=_group(records, "agent"),
            per_ticket=_group(records, "ticket_key"),
            agents_run=sorted({r.agent.value for r in records}),
            agents_skipped=skipped_agents(ctx, run), duration_s=run_duration(run),
            pass_rate=delivery.pass_rate if delivery else None,
            pass_rate_note="" if delivery else "No delivery yet",
            reduced_isolation=queries.reduced_isolation(ctx.conn, run.project_id, run_id))
    runs = ctx.runs.list_by_status(*RunStatus)
    records: list[UsageRecord] = []
    rows: list[RunRow] = []
    for run in runs:
        run_records = ctx.usage.for_run(run.id)
        records += run_records
        delivery = ctx.deliveries.get(run.id)
        rows.append(RunRow(run, summarize(run_records), run_duration(run),
                           delivery.pass_rate if delivery else None))
    rates = [r.pass_rate for r in rows if r.pass_rate is not None]
    return MetricsView(
        run=None, summary=summarize(records), per_agent=_group(records, "agent"),
        per_ticket=_group(records, "ticket_key"),
        agents_run=sorted({r.agent.value for r in records}),
        duration_s=sum(r.duration_s for r in rows) if rows else None,
        pass_rate=sum(rates) / len(rates) if rates else None,
        pass_rate_note=f"average over {len(rates)} delivered run(s)" if rates else
        "No delivered runs yet", runs=sorted(rows, key=lambda r: r.run.started_at, reverse=True))
