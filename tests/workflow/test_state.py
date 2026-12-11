"""T05-05: state, reducers and checkpoint serialisation."""

from __future__ import annotations

import warnings

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from factory.orchestration.state import (
    FactoryState,
    allowed_types,
    append,
    append_unique,
    latest,
    merge_dicts,
    model,
    serializer,
)
from factory.schemas.plan import ImplementationPlan
from factory.schemas.reports import TestReport
from factory.schemas.specs import TaskProfile
from tests.unit.m04.samples import todo_architecture, todo_requirements


def test_reducers():
    assert latest("a", None) == "a" and latest("a", "b") == "b"
    assert merge_dicts({"T1": {"ok": 1}}, {"T2": {"ok": 2}}) == {"T1": {"ok": 1},
                                                                 "T2": {"ok": 2}}
    assert append(["x"], ["y"]) == ["x", "y"]
    assert append_unique(["analyst"], ["analyst", "planner"]) == ["analyst", "planner"]
    assert ("factory.schemas.specs", "TaskProfile") in allowed_types()
    assert ("factory.schemas.common", "Route") in allowed_types()


def _profile() -> TaskProfile:
    return TaskProfile(task_type="new_app", complexity="simple", route="new_app",
                       needs_requirements=True, needs_architecture=True,
                       agents=["classifier"], parallel_groups=[], validation=["compile"],
                       classified_by="rules", confidence=1.0, reasons=[])


async def test_parallel_writes_merge_and_models_survive_the_checkpoint(tmp_path):
    async def fan_out(state):
        return [Send("work", {"tid": t}) for t in ("T1", "T2", "T3")]

    async def start(state):
        return {"task_profile": _profile(), "requirements": todo_requirements(),
                "architecture": todo_architecture(), "plan": ImplementationPlan(tasks=[])}

    async def work(payload):
        tid = payload["tid"]
        return {"task_results": {tid: {"status": "done"}}, "handoff_notes": {tid: "n"},
                "skipped_agents": ["planner"], "errors": [f"{tid} note"],
                "stop_reason": "budget:calls" if tid == "T2" else None,
                "budget": {"calls": 3}}

    async def finish(state):
        return {"test_report": TestReport(passed=1, failed=0, errors=0, skipped=0,
                                          duration_s=0.1, failures=[],
                                          level_reached="acceptance",
                                          criteria_coverage={"AC-1": "pass"},
                                          isolation="docker")}

    graph = StateGraph(FactoryState)
    graph.add_node("start", start)
    graph.add_node("work", work)
    graph.add_node("finish", finish)
    graph.add_edge(START, "start")
    graph.add_conditional_edges("start", fan_out, ["work"])
    graph.add_edge("work", "finish")
    graph.add_edge("finish", END)
    config = {"configurable": {"thread_id": "run-1"}}
    with warnings.catch_warnings():
        warnings.simplefilter("error")       # an unregistered type would warn
        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "cp.db")) as saver:
            saver.serde = serializer()
            app = graph.compile(checkpointer=saver)
            result = await app.ainvoke({"run_id": "run-1"}, config)
            restored = (await app.aget_state(config)).values
    assert set(result["task_results"]) == {"T1", "T2", "T3"}
    assert result["skipped_agents"] == ["planner"] and len(result["errors"]) == 3
    assert result["stop_reason"] == "budget:calls"
    assert isinstance(restored["task_profile"], TaskProfile)
    assert model(restored, "architecture", type(todo_architecture())).endpoints
    assert model({"plan": {"tasks": []}}, "plan", ImplementationPlan).tasks == []
    assert restored["test_report"].criteria_coverage == {"AC-1": "pass"}
