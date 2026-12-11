"""T05-13: budget stop and partial delivery (AC-M05-09)."""

from __future__ import annotations

from factory.orchestration.fakes import mock_deps
from factory.schemas.runs import RunStatus
from factory.storage.repos import EventLog
from tests.workflow.conftest import TODO_REQUEST, make_policy, run_request


async def test_ac_m05_09_budget_exhaustion_mid_run_delivers_partial(tmp_path):
    policy = make_policy(budgets={"balanced": {"max_calls": 3}})
    deps = mock_deps(tmp_path, policy=policy)
    try:
        run, outcome = await run_request(deps, TODO_REQUEST)
        assert outcome.status == RunStatus.partial
        assert outcome.values["stop_reason"] == "budget:calls"
        assert "partial" in outcome.values["labels"]
        stored = deps.runs.get(run.id)
        assert stored.status == RunStatus.partial and stored.stop_reason == "budget:calls"
        assert stored.finished_at is not None
        delivery = deps.deliveries.get(run.id)
        assert "partial" in delivery.labels
        # analyst, architect and QA spent the budget; no developer call got through
        assert [r.agent for r in deps.gateway.requests[:3]] == ["analyst", "architect", "qa"]
        steps = [e.data for e in EventLog(deps.conn).since(run.project_id)
                 if e.kind == "run_step" and e.data["phase"] == "start"]
        names = [s["step"] for s in steps]
        assert "merge_queue" not in names and "integrate" not in names   # skipped after stop
        assert names[-1] == "deliver"
        assert outcome.values["budget"]["calls"] == 3
    finally:
        deps.conn.close()


async def test_budget_stop_before_any_spec_still_delivers(tmp_path):
    policy = make_policy(budgets={"balanced": {"max_calls": 1}})
    deps = mock_deps(tmp_path, policy=policy)
    try:
        run, outcome = await run_request(deps, TODO_REQUEST)
        assert outcome.status == RunStatus.partial
        assert outcome.values["stop_reason"] == "budget:calls"
        assert deps.deliveries.get(run.id) is not None
        assert outcome.values.get("plan") is None
    finally:
        deps.conn.close()
