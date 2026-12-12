"""T08-10: demo mode. Latency from `mock_demo`, and two demo requests: "leave summary" (the first
answer is wrong, the fix loop repairs it: the fix-loop round trip) and "leave calendar" (the
fix repeats the same failure, the task is parked). The sandbox is `FakeSandbox` with scripted
failures that appear only once the QA tests are in `main/`, as in the real sandbox; the
rehearsal (docs/demo.md) runs the same requests against Docker."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
import yaml

from factory.core.policy import load_policy
from factory.llm.providers.mock import MockConfig, MockProvider
from factory.llm.providers.registry import load_provider_config
from factory.orchestration.fakes import (
    FakeSandbox,
    failing_report,
    failure,
    mock_deps,
)
from factory.orchestration.runner import Orchestrator, create_run
from factory.schemas.common import utcnow
from factory.schemas.project import Project, ProjectSource
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import TicketMarker, TicketStatus, TicketType

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "fixtures" / "repos" / "python_fastapi"
SUMMARY_REQUEST = ("Add leave summary: an endpoint GET /summary that counts leave requests "
                   "by status.")
CALENDAR_REQUEST = ("Add a leave calendar: an endpoint GET /calendar/leaves.ics that exports "
                    "approved leave as an iCalendar file.")
SUMMARY_TEST = "tests/test_summary_criteria.py::test_ac_1_summary_lists_all_statuses"
CALENDAR_TEST = "tests/test_calendar_criteria.py::test_ac_1_calendar_is_text_calendar"


def when_tested(test_path: str, code_path: str, flawed: str, test_id: str, message: str):
    """A rule like the real sandbox: the criteria test fails while the flawed code is in
    `main/`, and only once the QA test file has been written there (the integration check)."""
    def rule(call):
        code = call.read(code_path)
        if call.kind != "main" or call.read(test_path) is None or code is None \
                or flawed not in code:
            return None
        return failing_report(call.workspace, call.levels, failure(test_id, message,
                                                                    file=test_path))
    return rule


def demo_sandbox(request: str) -> FakeSandbox:
    """Scripted failures: the summary is wrong until its fix; the calendar never is."""
    if request == SUMMARY_REQUEST:
        return FakeSandbox([when_tested(
            "tests/test_summary_criteria.py", "app/routers/summary.py", "dict(Counter(",
            SUMMARY_TEST, "assert set() == {'pending', 'approved', 'rejected'}")])
    return FakeSandbox([when_tested(
        "tests/test_calendar_criteria.py", "app/routers/calendar.py", "PlainTextResponse(",
        CALENDAR_TEST, "assert 'text/plain; charset=utf-8'.startswith('text/calendar')")])


async def run_demo(tmp_path, request: str, strategy: str = "parallel"):
    deps = mock_deps(tmp_path, sandbox=demo_sandbox(request))
    project = Project(id="pdemo", key="LM", name="Leave tracker",
                      source=ProjectSource(kind="local", url=None, branch=None,
                                           path=str(SAMPLE)), created_at=utcnow())
    deps.projects.create(project)
    from factory.onboarding.service import onboard

    deps.onboard = lambda p: onboard(p, conn=deps.conn, sandbox=deps.sandbox, policy=deps.policy,
                                     workspaces_root=deps.workspaces_root,
                                     allowed_roots=[ROOT / "fixtures" / "repos"])
    epic = deps.tickets.create_epic(project.id, request[:60], request)
    run = create_run(deps, project.id, epic.key, strategy=strategy)
    async with Orchestrator(deps) as orch:
        outcome = await orch.start(run.id)
    return deps, run, outcome


async def test_summary_request_shows_a_fix_loop_round_trip(tmp_path):
    deps, run, outcome = await run_demo(tmp_path, SUMMARY_REQUEST)
    try:
        (task,) = [deps.tickets.get(t.ticket_key) for t in outcome.values["plan"].tasks]
        assert task.title == "T1: Module summary"
        assert outcome.status == RunStatus.done
        assert task.attempts == 1 and task.status == TicketStatus.closed     # fixed once, merged
        fixes = [r for r in deps.gateway.requests if r.prompt_version.startswith("developer_fix")]
        assert len(fixes) == 1
        assert "test_ac_1_summary_lists_all_statuses" in fixes[0].messages[-1].content
        bugs = deps.tickets.of_epic(run.project_id, run.epic_key, TicketType.bug)
        assert bugs                                                  # the failure shows as a bug
        assert deps.deliveries.get(run.id).pass_rate == 1.0
    finally:
        deps.conn.close()


async def test_calendar_request_shows_a_parked_task(tmp_path):
    deps, run, outcome = await run_demo(tmp_path, CALENDAR_REQUEST)
    try:
        (task,) = [deps.tickets.get(t.ticket_key) for t in outcome.values["plan"].tasks]
        assert task.title == "T1: Module calendar"
        assert task.ledger_state.value == "parked" and TicketMarker.parked in task.markers
        # nothing could be merged, so there is nothing to deliver: the run is `failed`
        assert outcome.status == RunStatus.failed
        assert deps.runs.get(run.id).status == RunStatus.failed
    finally:
        deps.conn.close()


@pytest.mark.parametrize("strategy", ["sequential", "adaptive"])
@pytest.mark.parametrize("request_text,status", [(SUMMARY_REQUEST, RunStatus.done),
                                                 (CALENDAR_REQUEST, RunStatus.failed)])
async def test_the_demo_requests_work_under_every_strategy(tmp_path, strategy, request_text,
                                                           status):
    deps, _run, outcome = await run_demo(tmp_path, request_text, strategy)
    try:
        assert outcome.status == status
    finally:
        deps.conn.close()


def test_mock_demo_has_latency_and_the_same_fixtures_as_mock():
    demo = load_provider_config("mock_demo", ROOT / "config")
    plain = load_provider_config("mock", ROOT / "config")
    assert demo["kind"] == "mock" and demo["fixtures_dir"] == plain["fixtures_dir"]
    low, high = demo["latency_ms"]
    assert 100 <= low < high <= 2000 and plain["latency_ms"] == 0


def test_demo_latency_is_real_but_repeatable():
    import asyncio

    from factory.llm.providers.base import ProviderRequest
    from factory.schemas.llm import Message

    config = MockConfig(fixtures_dir=str(ROOT / "fixtures" / "mock_llm"), latency_ms=(40, 60),
                        seed=7)

    def delays() -> list[float]:
        provider = MockProvider(config, base_dir=ROOT)
        out = []
        for _ in range(3):
            started = time.perf_counter()
            asyncio.run(provider.complete(ProviderRequest(
                model="m", messages=[Message(role="user", content="hello")], max_tokens=10,
                temperature=0.0, agent="analyst")))
            out.append(round(time.perf_counter() - started, 1))
        return out
    first = delays()
    assert all(d >= 0.04 for d in first) and first == delays()


def test_policy_still_validates_and_yaml_loads():
    assert load_policy(ROOT / "config" / "policy.yaml")
    assert yaml.safe_load((ROOT / "config" / "providers" / "mock_demo.yaml").read_text())
