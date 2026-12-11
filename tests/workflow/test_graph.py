"""T05-06: graph skeleton and routing for the four routes (AC-M05-02, AC-M05-03)."""

from __future__ import annotations

from langgraph.types import Send

from factory.orchestration import routing as r
from factory.orchestration.graph import NODES, build_graph
from factory.schemas.runs import RunStatus
from tests.workflow.conftest import (
    BUG_REQUEST,
    CSV_REQUEST,
    FIXTURE_REPOS,
    SAMPLE_REPO,
    TODO_REQUEST,
    run_request,
)
from tests.workflow.test_state import _profile


def _state(route: str, strategy: str = "parallel", **extra) -> dict:
    profile = _profile().model_copy(update={"route": route})
    return {"task_profile": profile, "strategy": strategy, **extra}


def _prompts(deps) -> list[str]:
    return [req.prompt_version.split("@")[0] for req in deps.gateway.requests]


def test_graph_has_every_node(deps):
    graph = build_graph(deps)
    assert set(NODES) <= set(graph.nodes)
    assert graph.compile() is not None


def test_routing_by_route_and_strategy():
    assert r.after_classify(_state("bug_fix")) == "locate_context"
    assert r.after_classify(_state("feature")) == "spec_combined"
    assert r.after_classify(_state("feature", "sequential")) == "analyst"
    assert r.after_classify(_state("new_app")) == "analyst"
    assert r.after_classify(_state("analysis_only")) == "analyst"
    assert r.after_locate(_state("bug_fix")) == "plan"
    assert r.after_locate(_state("bug_fix", "sequential")) == "analyst"
    assert r.after_analyst(_state("analysis_only")) == "plan_only"
    assert r.after_analyst(_state("new_app")) == "architect"


def test_every_edge_honours_the_stop_reason():
    stopped = _state("new_app", stop_reason="budget:calls", batch=["T1"], next="review")
    for edge in (r.after_classify, r.after_locate, r.after_analyst, r.after_dispatch,
                 r.then("plan"), r.by_hint("review")):
        assert edge(stopped) == r.DELIVER


def test_dispatch_fans_out_with_send():
    sends = r.after_dispatch(_state("new_app", batch=["QA", "T1"], run_id="x"))
    assert [type(s) for s in sends] == [Send, Send]
    assert [(s.node, s.arg["task_id"]) for s in sends] == [("qa_worker", "QA"),
                                                           ("task_worker", "T1")]
    assert r.after_dispatch(_state("new_app", batch=[], gate_alert="a1")) == "alert_gate"
    assert r.after_dispatch(_state("new_app", batch=[], gate_alert="")) == "integrate"


async def test_new_app_route_runs_analyst_then_architect(deps):
    _run, outcome = await run_request(deps, TODO_REQUEST)
    assert outcome.status == RunStatus.done
    assert _prompts(deps) == ["analyst", "architect", "qa_criteria", "developer", "developer",
                              "developer"]
    assert outcome.values["skipped_agents"] == []


async def test_ac_m05_02_bug_fix_route_makes_at_most_two_calls(deps):
    _run, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                     key="LM")
    assert outcome.status == RunStatus.done
    assert deps.gateway.count() <= 2
    agents = {req.agent for req in deps.gateway.requests}
    assert not agents & {"analyst", "architect", "planner"}
    assert set(outcome.values["skipped_agents"]) >= {"analyst", "architect", "planner"}
    (task,) = outcome.values["plan"].tasks
    assert task.kind == "fix" and "app/services.py" in task.files
    assert "app/services.py" in {ref.path for ref in outcome.values["code_refs"]}


async def test_ac_m05_03_feature_route_uses_exactly_one_spec_call(deps):
    _run, outcome = await run_request(deps, CSV_REQUEST, kind="local", path=SAMPLE_REPO,
                                     key="LM")
    assert outcome.status == RunStatus.done
    prompts = _prompts(deps)
    assert prompts.count("spec_combined") == 1
    assert "analyst" not in prompts and "architect" not in prompts
    assert outcome.values["requirements"].criteria and outcome.values["architecture"].endpoints


async def test_analysis_only_route_plans_without_code(deps):
    run, outcome = await run_request(deps, "Add an endpoint that lists every order",
                                     kind="local", path=FIXTURE_REPOS / "java_spring", key="JS")
    assert outcome.values["task_profile"].route == "analysis_only"
    assert outcome.status == RunStatus.done
    assert _prompts(deps) == ["analyst"]
    tickets = deps.tickets.of_epic(run.project_id, run.epic_key)
    assert tickets and {t.type for t in tickets} == {"story"}
    assert deps.sandbox.calls == [] or all(c.kind == "main" for c in deps.sandbox.calls)
