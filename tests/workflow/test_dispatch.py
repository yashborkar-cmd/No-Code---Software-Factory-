"""T05-08: dispatch with `Send`, the concurrency cap, the QA criteria task in parallel
(AC-M05-04)."""

from __future__ import annotations

import pytest

from factory.orchestration.fakes import FakeSandbox, mock_deps
from factory.schemas.runs import RunStatus
from factory.storage.repos import EventLog
from tests.workflow.conftest import TODO_REQUEST, make_policy, run_request


def _batches(deps, project_id: str) -> list[list[str]]:
    return [e.data["batch"] for e in EventLog(deps.conn).since(project_id)
            if e.kind == "dispatched" and e.data["batch"]]


def _overlap(a: dict, b: dict) -> bool:
    return a["started"] < b["finished"] and b["started"] < a["finished"]


@pytest.fixture
def slow(tmp_path):
    def make(cap: int, strategy: str = "parallel"):
        policy = make_policy(concurrency={"max_tasks_per_epic": cap})
        return mock_deps(tmp_path / f"{strategy}{cap}", policy=policy,
                         sandbox=FakeSandbox(delay_s=0.25)), strategy
    return make


async def test_ac_m05_04_parallel_tasks_overlap_and_qa_runs_alongside(slow):
    deps, strategy = slow(3)
    run, outcome = await run_request(deps, TODO_REQUEST, strategy=strategy)
    assert outcome.status == RunStatus.done
    results = outcome.values["task_results"]
    assert _overlap(results["T1"], results["T3"])          # independent tasks, same batch
    batches = _batches(deps, run.project_id)
    assert batches[0] == ["QA", "T1", "T3"] and batches[1] == ["T2"]
    assert all(len(b) <= 3 for b in batches)
    assert 2 <= deps.sandbox.max_active <= 3
    deps.conn.close()


async def test_ac_m05_04_never_more_than_the_cap(slow):
    deps, strategy = slow(2)
    run, outcome = await run_request(deps, TODO_REQUEST, strategy=strategy)
    assert outcome.status == RunStatus.done
    batches = _batches(deps, run.project_id)
    assert batches == [["QA", "T1"], ["T2", "T3"]]
    assert deps.sandbox.max_active <= 2
    results = outcome.values["task_results"]
    assert _overlap(results["T2"], results["T3"])
    deps.conn.close()


@pytest.mark.parametrize("strategy", ["sequential", "adaptive"])
async def test_one_task_at_a_time_without_the_fan_out(slow, strategy):
    deps, strategy = slow(3, strategy)
    run, outcome = await run_request(deps, TODO_REQUEST, strategy=strategy)
    assert outcome.status == RunStatus.done
    assert all(len(b) == 1 for b in _batches(deps, run.project_id))
    assert deps.sandbox.max_active == 1
    results = outcome.values["task_results"]
    assert not _overlap(results["T1"], results["T3"])
    deps.conn.close()
