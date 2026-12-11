"""T05-17: alert 4 pauses the run; after the provider recovers the run resumes from the
checkpoint without repeating finished nodes (AC-M05-11)."""

from __future__ import annotations

from datetime import timedelta

from factory.orchestration.alerts import DELIVER_PARTIAL, RETRY, AlertService
from factory.orchestration.fakes import mock_deps
from factory.orchestration.runner import Orchestrator
from factory.schemas.alerts import AlertKind
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import TicketMarker
from tests.workflow.conftest import TODO_REQUEST, new_run


def _prompts(deps) -> list[str]:
    return [r.prompt_version.split("@")[0] for r in deps.gateway.requests]


async def _start(tmp_path, faults: list[str]):
    deps = mock_deps(tmp_path, faults=faults)
    run = new_run(deps, TODO_REQUEST)
    async with Orchestrator(deps) as orch:
        outcome = await orch.start(run.id)
    return deps, run, outcome


async def test_ac_m05_11_provider_failure_pauses_the_whole_run(tmp_path):
    deps, run, outcome = await _start(tmp_path, ["ok", "fatal"])     # architect fails
    try:
        assert outcome.waiting and outcome.status == RunStatus.waiting_human
        assert deps.runs.get(run.id).status == RunStatus.waiting_human
        (alert,) = deps.alerts.list(run.id)
        assert alert.kind == AlertKind.provider_failure
        assert alert.options == [RETRY, DELIVER_PARTIAL]
        assert alert.default_option == DELIVER_PARTIAL
        assert outcome.interrupts[0]["node"] == "architect"
        assert TicketMarker.escalated in deps.tickets.get(run.epic_key).markers
        assert outcome.values.get("plan") is None                   # nothing after it ran
    finally:
        deps.conn.close()


async def test_ac_m05_11_resumes_from_the_checkpoint_after_recovery(tmp_path):
    deps, run, _ = await _start(tmp_path, ["ok", "fatal"])
    try:
        (alert,) = deps.alerts.list(run.id)
        AlertService(deps).answer(alert.id, RETRY)                 # the operator retries
        async with Orchestrator(deps) as orch:                     # a new process
            final = await orch.resume(run.id, RETRY)
        assert final.status == RunStatus.done
        prompts = _prompts(deps)
        assert prompts.count("analyst") == 1                       # not repeated
        assert prompts.count("architect") == 2                     # failed, then retried
        assert deps.alerts.get(alert.id).status == "answered"
        assert TicketMarker.escalated not in deps.tickets.get(run.epic_key).markers
    finally:
        deps.conn.close()


async def test_ac_m05_11_parallel_tasks_all_wait_and_resume(tmp_path):
    # analyst, architect ok; the three calls of the first parallel batch fail
    deps, run, outcome = await _start(tmp_path, ["ok", "ok", "fatal", "fatal", "fatal"])
    try:
        assert outcome.waiting and len(outcome.interrupts) == 3
        assert len(deps.alerts.list(run.id)) == 1                  # one per root cause
        async with Orchestrator(deps) as orch:
            final = await orch.resume(run.id, RETRY)
        assert final.status == RunStatus.done
        prompts = _prompts(deps)
        assert prompts.count("analyst") == 1 and prompts.count("architect") == 1
        assert prompts.count("qa_criteria") == 2                   # failed + retried
        assert prompts.count("developer") == 3 + 2                 # T1, T3 failed once
    finally:
        deps.conn.close()


async def test_alert4_default_delivers_a_partial_result(tmp_path):
    deps, run, _ = await _start(tmp_path, ["ok", "fatal", "fatal", "fatal"])
    try:
        (alert,) = deps.alerts.list(run.id)
        (defaulted,) = AlertService(deps).sweep(alert.deadline + timedelta(seconds=1))
        assert defaulted.answer == DELIVER_PARTIAL
        (job,) = deps.jobs.list("queued")
        async with Orchestrator(deps) as orch:
            final = await orch.resume(run.id, job.payload["answer"])
        assert final.status == RunStatus.partial
        assert final.values["stop_reason"] == "provider_failure"
        assert "partial" in deps.deliveries.get(run.id).labels
    finally:
        deps.conn.close()
