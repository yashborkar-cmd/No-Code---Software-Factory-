"""Parallel build: `dispatch` (claims ready tasks, `Send` fan-out up to the cap, the QA
criteria-test task alongside), `qa_worker`, `collect`, and `alert_gate` (alert 7)."""

from __future__ import annotations

from langgraph.types import interrupt

from factory.agents.qa import generate_contract_tests
from factory.agents.types import QACriteriaInput
from factory.core.errors import ParseError
from factory.orchestration.alerts import AlertService, tickets_of
from factory.orchestration.runtime import RunContext, node
from factory.orchestration.strategies import max_in_flight
from factory.orchestration.workspaces import FilePatch, PatchSet, read_file
from factory.schemas.alerts import Alert, AlertKind
from factory.schemas.common import Route
from factory.schemas.runs import RunStatus
from factory.schemas.specs import RequirementsSpec
from factory.schemas.tickets import LedgerState, TicketStatus, TicketType

QA = "QA"
STYLE_CHARS = 1500


def ambiguity_alerts(rc: RunContext) -> list[Alert]:
    return [a for a in rc.deps.alerts.list(rc.run_id)
            if a.kind == AlertKind.high_impact_ambiguity]


def held_tasks(rc: RunContext, open_alerts: list[Alert]) -> set[str]:
    """Tasks that touch a story of an open alert 7 wait; the rest continue."""
    criteria: set[str] = set()
    for alert in open_alerts:
        for key in tickets_of(alert):
            ticket = rc.deps.tickets.get(key)
            if ticket.type == TicketType.story:
                criteria |= set(ticket.criteria_ids)
    return {t.id for t in rc.plan.tasks if set(t.criteria_ids) & criteria}


def record_answers(rc: RunContext, closed: list[Alert]) -> dict:
    """Answered or defaulted alert-7 questions become recorded assumptions."""
    spec = rc.requirements
    if not closed or spec is None:
        return {}
    how = {"defaulted": "default", "answered": "answered"}
    lines = [f"{a.question} Answer: {a.answer} ({how.get(a.status, a.status)})" for a in closed]
    for alert in closed:
        for key in tickets_of(alert):
            rc.deps.tickets.comment(key, "orchestrator", f"Assumption recorded: {alert.answer}")
    updated = spec.model_copy(update={"assumptions": [*spec.assumptions, *lines]})
    return {"requirements": RequirementsSpec.model_validate(updated.model_dump()),
            "gated": [a.id for a in closed]}


def _style(rc: RunContext) -> str | None:
    tests = rc.ws.main / "tests"
    if not tests.is_dir():
        return None
    for path in sorted(tests.glob("test_*.py")):
        text = read_file(rc.ws.main, path.relative_to(rc.ws.main).as_posix())
        if text:
            return text[:STYLE_CHARS]
    return None


class BuildNodes:
    deps: object

    @node
    async def dispatch(self, rc: RunContext) -> dict:
        plan, ledger = rc.plan, rc.ledger
        alerts = ambiguity_alerts(rc)
        gated = set(rc.state.get("gated") or [])
        patch = record_answers(rc, [a for a in alerts if a.status != "open"
                                    and a.id not in gated])
        open_alerts = [a for a in alerts if a.status == "open"]
        held = held_tasks(rc, open_alerts)
        for task in ledger.with_state(plan, LedgerState.running):   # orphans of a crash
            ledger.move(task.ticket_key, LedgerState.retry_queued)
        ledger.release_ready(plan, held)
        cap = max_in_flight(rc.strategy, rc.policy.concurrency.max_tasks_per_epic)
        batch: list[str] = []
        requirements = rc.requirements
        if (requirements and requirements.criteria and plan.tasks and QA not in
                (rc.state.get("task_results") or {})):
            batch.append(QA)
        for task in ledger.with_state(plan, LedgerState.ready, LedgerState.retry_queued):
            if len(batch) >= cap:
                break
            if task.id not in held and ledger.claim(task.ticket_key):
                batch.append(task.id)
        if batch and requirements:
            for story in rc.deps.tickets.of_epic(rc.project_id, rc.epic_key, TicketType.story):
                if story.status == TicketStatus.todo:
                    rc.deps.tickets.walk(story.key, TicketStatus.in_progress, "build started")
        waiting = [a for a in open_alerts
                   if held & held_tasks(rc, [a])] if not batch and held else []
        rc.event("dispatched", batch=batch, held=sorted(held))
        return {**patch, "batch": batch, "gate_alert": waiting[0].id if waiting else ""}

    @node
    async def qa_worker(self, rc: RunContext) -> dict:
        """Criteria tests (one LLM call) plus contract tests (no LLM), kept aside as the
        `QA` patch set until the integration check."""
        arch, requirements = rc.architecture, rc.requirements
        profile = None if rc.route == Route.new_app else rc.profile
        files = generate_contract_tests(arch, profile) if arch else []
        errors = []
        try:
            data = QACriteriaInput(criteria=requirements.criteria, architecture=arch,
                                   existing_test_style=_style(rc))
            change = await rc.call(lambda: rc.deps.agents.qa.run(data, rc.agent_ctx()))
            files += change.files
            note = change.handoff_note
        except ParseError as exc:
            errors.append(f"QA criteria tests unusable: {exc}")
            note = ""
        rc.ws.save_patch(PatchSet(task_id=QA, files={
            f.path: FilePatch(before=None, after=f.content) for f in files}))
        return {"task_results": {QA: {"status": "done", "files": sorted(f.path for f in files),
                                      "note": note}}, "errors": errors}

    @node
    async def collect(self, rc: RunContext) -> dict:
        return {"batch": [], "budget": rc.budget_snapshot()}

    @node
    async def alert_gate(self, rc: RunContext) -> dict:
        """Nothing else can run: wait for the alert-7 answer (or its default)."""
        alert_id = rc.state.get("gate_alert")
        if not alert_id:
            return {}
        alert = rc.deps.alerts.get(alert_id)
        if alert is not None and alert.status == "open":
            rc.deps.runs.set_status(rc.run_id, RunStatus.waiting_human)
            answer = interrupt({"alert_id": alert_id, "kind": alert.kind.value})
            AlertService(rc.deps).ensure_closed(alert_id, str(answer))
            rc.deps.runs.set_status(rc.run_id, RunStatus.running)
        return {"gate_alert": ""}


__all__ = ["QA", "BuildNodes", "ambiguity_alerts", "held_tasks", "record_answers"]
