"""`deliver`: pass rate, alert 10, the delivery (M07), closing tickets, run status."""

from __future__ import annotations

from factory.core.errors import ContractError
from factory.orchestration.alerts import AlertService
from factory.orchestration.delivery import builder, criteria_pass_rate
from factory.orchestration.runtime import RunContext, node
from factory.orchestration.state import model
from factory.schemas.project import ProjectMode
from factory.schemas.reports import TestReport
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import LedgerState, TicketStatus, TicketType


def run_status(rc: RunContext) -> RunStatus:
    if rc.state.get("stop_reason"):
        return RunStatus.partial
    tasks = rc.plan.tasks
    if not tasks:
        return RunStatus.done
    parked = rc.ledger.with_state(rc.plan, LedgerState.parked)
    done = rc.ledger.with_state(rc.plan, LedgerState.done)
    if not done:
        return RunStatus.failed
    return RunStatus.partial if parked or len(done) < len(tasks) else RunStatus.done


class DeliverNodes:
    deps: object

    @node
    async def deliver(self, rc: RunContext) -> dict:
        state = rc.state
        report = model(state, "test_report", TestReport)
        pass_rate = criteria_pass_rate(report.criteria_coverage if report else None)
        labels = list(state.get("labels") or [])
        if state.get("stop_reason"):
            labels.append("partial")
        try:
            if rc.profile.mode == ProjectMode.unverified:
                labels.append("unverified")
        except ContractError:
            pass                                   # onboarding never finished
        alerts = []
        threshold = rc.policy.alerts.pass_rate_threshold
        if pass_rate is not None and pass_rate < threshold:
            alerts.append(AlertService(rc.deps).low_pass_rate(rc, pass_rate, threshold).id)
            labels.append("needs_review")
        labels = sorted(set(labels))
        status = run_status(rc)
        delivery = builder(rc.deps)(rc.run_id, {**state, "labels": labels,
                                                "pass_rate": pass_rate,
                                                "run_status": status.value}, rc.deps)
        rc.deps.deliveries.save(delivery)
        tickets = rc.deps.tickets
        for ticket in tickets.of_epic(rc.project_id, rc.epic_key):
            if ticket.status == TicketStatus.resolved:
                tickets.move(ticket.key, TicketStatus.closed, "delivery completed")
        if rc.deps.tickets.get(rc.epic_key).type == TicketType.epic:
            tickets.walk(rc.epic_key, TicketStatus.closed, "delivery completed")
        rc.deps.runs.set_status(rc.run_id, status, stop_reason=state.get("stop_reason"),
                                finished_at=rc.deps.clock())
        rc.event("run_finished", status=status.value, labels=labels, pass_rate=pass_rate)
        return {"labels": labels, "alerts": alerts, "budget": rc.budget_snapshot()}


__all__ = ["DeliverNodes", "run_status"]
