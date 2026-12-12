"""T08-10: demo mode. Latency from `mock_demo`, and a request whose run shows a fix-loop round
trip (task T1 is fixed on its second try) and a parked task (task T2 repeats the same failure
and is parked), so the run ends `partial`. The sandbox is `FakeSandbox` with scripted failures; the
rehearsal runs the same request against the real sandbox."""

from __future__ import annotations

import time
from pathlib import Path

import yaml

from factory.core.policy import load_policy
from factory.llm.providers.mock import MockConfig, MockProvider
from factory.llm.providers.registry import load_provider_config
from factory.orchestration.fakes import (
    FakeSandbox,
    fail_when,
    mock_deps,
)
from factory.orchestration.runner import Orchestrator, create_run
from factory.schemas.common import utcnow
from factory.schemas.project import Project, ProjectSource
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import TicketMarker, TicketStatus

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "fixtures" / "repos" / "python_fastapi"
DEMO_REQUEST = ("Add leave insights: an endpoint GET /summary that counts leave requests by "
                "status and an endpoint GET /calendar/leaves.ics that exports approved leave "
                "as an iCalendar file.")
T1_TEST = "tests/test_insights_criteria.py::test_ac_1_summary_lists_all_statuses"
T2_TEST = "tests/test_insights_criteria.py::test_ac_3_calendar_is_text_calendar"
T2_MESSAGE = "assert 'text/plain; charset=utf-8'.startswith('text/calendar')"


def demo_sandbox() -> FakeSandbox:
    return FakeSandbox([
        fail_when("app/routers/summary.py", "dict(Counter(", T1_TEST,
                  "assert set() == {'pending', 'approved', 'rejected'}", kind="task"),
        fail_when("app/routers/calendar.py", "PlainTextResponse(", T2_TEST, T2_MESSAGE,
                  kind="task"),
    ])


async def run_demo(tmp_path, strategy: str = "parallel"):
    deps = mock_deps(tmp_path, sandbox=demo_sandbox())
    project = Project(id="pdemo", key="LM", name="Leave tracker",
                      source=ProjectSource(kind="local", url=None, branch=None,
                                           path=str(SAMPLE)), created_at=utcnow())
    deps.projects.create(project)
    from factory.onboarding.service import onboard

    deps.onboard = lambda p: onboard(p, conn=deps.conn, sandbox=deps.sandbox, policy=deps.policy,
                                     workspaces_root=deps.workspaces_root,
                                     allowed_roots=[ROOT / "fixtures" / "repos"])
    epic = deps.tickets.create_epic(project.id, "Leave insights", DEMO_REQUEST)
    run = create_run(deps, project.id, epic.key, strategy=strategy)
    async with Orchestrator(deps) as orch:
        outcome = await orch.start(run.id)
    return deps, run, outcome


async def test_demo_request_shows_a_fix_loop_round_trip_and_a_parked_task(tmp_path):
    deps, run, outcome = await run_demo(tmp_path)
    try:
        tasks = {t.id: deps.tickets.get(t.ticket_key) for t in outcome.values["plan"].tasks}
        assert {t.id: t.title for t in outcome.values["plan"].tasks} == {
            "T1": "Module summary", "T2": "Module calendar"}
        # T1: failed once, fixed on the second try, merged
        assert tasks["T1"].attempts == 1 and tasks["T1"].status == TicketStatus.closed
        fixes = [r for r in deps.gateway.requests if r.prompt_version.startswith("developer_fix")]
        assert len(fixes) == 2                                  # one for T1, one for T2
        assert any(T1_TEST in r.messages[-1].content for r in fixes)
        # T2: the same failure came back, so it is parked (parked marker, ledger state parked)
        assert tasks["T2"].ledger_state.value == "parked"
        assert TicketMarker.parked in tasks["T2"].markers
        # the run is partial: the summary is delivered, the calendar is not
        assert outcome.status == RunStatus.partial
        assert any("GET /calendar/leaves.ics" in e for e in outcome.values["errors"])
        assert deps.runs.get(run.id).status == RunStatus.partial
    finally:
        deps.conn.close()


async def test_the_same_demo_request_works_under_every_strategy(tmp_path):
    for strategy in ("sequential", "adaptive"):
        deps, _run, outcome = await run_demo(tmp_path / strategy, strategy)
        try:
            assert outcome.status == RunStatus.partial, strategy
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
