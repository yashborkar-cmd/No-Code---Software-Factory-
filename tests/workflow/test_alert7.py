"""T05-16: alert 7 pauses only the affected stories, resumes on an answer, and applies the
default after the deadline (AC-M05-10)."""

from __future__ import annotations

import json
import re
from datetime import timedelta

import yaml

from factory.orchestration.alerts import AlertService
from factory.orchestration.fakes import MOCK_FIXTURES, mock_deps
from factory.orchestration.runner import Orchestrator
from factory.schemas.alerts import AlertKind
from factory.schemas.runs import JobKind, RunStatus
from factory.schemas.tickets import LedgerState, TicketMarker, TicketStatus, TicketType
from tests.workflow.conftest import TODO_REQUEST, new_run, scripted_fixtures

QUESTION = "Should deleting a to-do also erase the personal data of its owner?"
DEFAULT = "Yes: erase the owner's personal data with the to-do"


def _analyst_with_question() -> str:
    data = yaml.safe_load((MOCK_FIXTURES / "analyst" / "todo_app.yaml").read_text("utf-8"))
    spec = json.loads(re.search(r"\{.*\}", data["response"], re.S).group(0))
    spec["questions"] = [{"text": QUESTION, "blocking": True, "impact": "high",
                          "default_answer": DEFAULT}]
    return "```json\n" + json.dumps(spec) + "\n```\n"


async def _paused(tmp_path):
    fixtures = scripted_fixtures(tmp_path, {"analyst": [("Build a to-do app",
                                                         _analyst_with_question())]})
    deps = mock_deps(tmp_path / "run", fixtures_dir=fixtures)
    run = new_run(deps, TODO_REQUEST)
    async with Orchestrator(deps) as orch:
        outcome = await orch.start(run.id)
    return deps, run, outcome


def _stories(deps, run) -> dict[str, object]:
    return {t.title.split(":")[0]: t for t in
            deps.tickets.of_epic(run.project_id, run.epic_key, TicketType.story)}


async def test_ac_m05_10_only_affected_stories_wait(tmp_path):
    deps, run, outcome = await _paused(tmp_path)
    try:
        assert outcome.waiting and outcome.status == RunStatus.waiting_human
        (alert,) = deps.alerts.list(run.id)
        assert alert.kind == AlertKind.high_impact_ambiguity and alert.default_option == DEFAULT
        assert outcome.interrupts[0]["alert_id"] == alert.id
        assert outcome.interrupts[0]["node"] == "alert_gate"
        stories = _stories(deps, run)
        assert TicketMarker.escalated in stories["US-2"].markers
        assert TicketMarker.escalated not in stories["US-1"].markers
        states = {t.id: deps.tickets.get(t.ticket_key).ledger_state
                  for t in outcome.values["plan"].tasks}
        # T2 touches US-2's criterion AC-3 and waits; T1 and T3 were built and merged.
        assert states == {"T1": LedgerState.done, "T2": LedgerState.pending,
                          "T3": LedgerState.done}
    finally:
        deps.conn.close()


async def test_ac_m05_10_resumes_on_an_answer(tmp_path):
    deps, run, _outcome = await _paused(tmp_path)
    try:
        (alert,) = deps.alerts.list(run.id)
        answer = "No: keep the owner's data"
        AlertService(deps).answer(alert.id, answer)
        (job,) = deps.jobs.list("queued")
        assert job.kind == JobKind.resume and job.payload["answer"] == answer
        async with Orchestrator(deps) as orch:
            final = await orch.resume(run.id, job.payload["answer"])
        assert final.status == RunStatus.done and not final.waiting
        assumptions = final.values["requirements"].assumptions
        assert any(QUESTION in a and answer in a and "(answered)" in a for a in assumptions)
        stories = _stories(deps, run)
        assert TicketMarker.escalated not in stories["US-2"].markers
        assert {t.status for t in stories.values()} == {TicketStatus.closed}
        # finished nodes did not run again: one analyst call, three developer builds
        prompts = [r.prompt_version.split("@")[0] for r in deps.gateway.requests]
        assert prompts.count("analyst") == 1 and prompts.count("developer") == 3
    finally:
        deps.conn.close()


async def test_ac_m05_10_default_applies_after_the_deadline(tmp_path):
    deps, run, _outcome = await _paused(tmp_path)
    try:
        (alert,) = deps.alerts.list(run.id)
        svc = AlertService(deps)
        assert svc.sweep(alert.deadline - timedelta(seconds=1)) == []
        (defaulted,) = svc.sweep(alert.deadline + timedelta(seconds=1))
        assert defaulted.status == "defaulted" and defaulted.answer == DEFAULT
        (job,) = deps.jobs.list("queued")
        async with Orchestrator(deps) as orch:
            final = await orch.resume(run.id, job.payload["answer"])
        assert final.status == RunStatus.done
        assert any(DEFAULT in a and "(default)" in a
                   for a in final.values["requirements"].assumptions)
    finally:
        deps.conn.close()
