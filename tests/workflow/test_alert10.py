"""T05-18: alert 10 at delivery: raised below the pass-rate threshold, delivery labelled
`needs_review`, notification only (AC-M05-12)."""

from __future__ import annotations

from datetime import timedelta

from factory.orchestration.alerts import AlertService
from factory.orchestration.fakes import FakeSandbox, fail_when, mock_deps
from factory.schemas.alerts import AlertKind
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import LedgerState, TicketStatus, TicketType
from tests.workflow.conftest import TODO_REQUEST, make_policy, run_request

AC3 = "tests/test_criteria.py::test_ac_3_delete_returns_204"


def _deps(tmp_path, **policy):
    sandbox = FakeSandbox([fail_when("tests/test_criteria.py", "test_ac_3", AC3,
                                     "assert 405 == 204", kind="main")])
    return mock_deps(tmp_path, sandbox=sandbox, policy=make_policy(**policy))


async def test_ac_m05_12_low_pass_rate_raises_alert_10_and_labels_needs_review(tmp_path):
    deps = _deps(tmp_path, retries={"fix_loop_max": 0})
    try:
        run, outcome = await run_request(deps, TODO_REQUEST)
        assert outcome.status == RunStatus.done and not outcome.waiting   # no pause
        coverage = outcome.values["test_report"].criteria_coverage
        assert coverage == {"AC-1": "pass", "AC-2": "pass", "AC-3": "fail"}
        delivery = deps.deliveries.get(run.id)
        assert abs(delivery.pass_rate - 2 / 3) < 1e-9
        assert "needs_review" in delivery.labels
        (alert,) = deps.alerts.list(run.id)
        assert alert.kind == AlertKind.low_pass_rate and alert.status == "open"
        assert alert.default_option == "needs_review" and "67%" in alert.question
        # the failing criterion has a bug ticket; its story is not resolved
        bugs = deps.tickets.of_epic(run.project_id, run.epic_key, TicketType.bug)
        assert len(bugs) == 1 and bugs[0].status == TicketStatus.todo
        stories = {s.title[:4]: s.status for s in
                   deps.tickets.of_epic(run.project_id, run.epic_key, TicketType.story)}
        assert stories == {"US-1": TicketStatus.closed, "US-2": TicketStatus.in_review}
        # the deadline default only records the label: nothing to resume
        AlertService(deps).sweep(alert.deadline + timedelta(seconds=1))
        assert deps.alerts.get(alert.id).status == "defaulted"
        assert deps.jobs.list("queued") == []
    finally:
        deps.conn.close()


async def test_no_alert_10_at_or_above_the_threshold(deps):
    run, _outcome = await run_request(deps, TODO_REQUEST)
    assert deps.alerts.list(run.id) == []
    assert deps.deliveries.get(run.id).labels == []


async def test_failed_fix_of_merged_code_keeps_it_and_still_delivers(tmp_path):
    deps = _deps(tmp_path)                       # default fix budget: the fix is tried
    try:
        run, outcome = await run_request(deps, TODO_REQUEST)
        assert outcome.status == RunStatus.done
        fixes = [r for r in deps.gateway.requests if r.prompt_version.startswith("developer_fix")]
        assert fixes and AC3 in fixes[0].messages[-1].content
        tasks = {t.id: deps.tickets.get(t.ticket_key) for t in outcome.values["plan"].tasks}
        assert {t.ledger_state for t in tasks.values()} == {LedgerState.done}
        assert {t.status for t in tasks.values()} == {TicketStatus.closed}
        assert "needs_review" in deps.deliveries.get(run.id).labels
    finally:
        deps.conn.close()
