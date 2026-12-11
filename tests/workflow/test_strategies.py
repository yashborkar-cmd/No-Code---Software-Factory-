"""T05-19: strategies sequential, adaptive and parallel (AC-M05-14)."""

from __future__ import annotations

import pytest

from factory.orchestration.fakes import FakeSandbox, mock_deps
from factory.orchestration.strategies import NoCacheGateway, config_for, max_in_flight
from factory.orchestration.workspaces import RunWorkspace
from factory.schemas.runs import RunStatus
from tests.workflow.conftest import BUG_REQUEST, SAMPLE_REPO, TODO_REQUEST, run_request


def test_strategy_configs():
    seq, ada, par = (config_for(s) for s in ("sequential", "adaptive", "parallel"))
    assert (seq.skip_by_route, seq.combined_spec, seq.cache, seq.parallel) == (
        False, False, False, False)
    assert (ada.skip_by_route, ada.combined_spec, ada.cache, ada.parallel) == (
        True, True, True, False)
    assert (par.skip_by_route, par.combined_spec, par.cache, par.parallel) == (
        True, True, True, True)
    assert max_in_flight(seq, 3) == max_in_flight(ada, 3) == 1 and max_in_flight(par, 3) == 3


async def _run(tmp_path, strategy: str):
    deps = mock_deps(tmp_path / strategy, sandbox=FakeSandbox())
    run, outcome = await run_request(deps, TODO_REQUEST, strategy=strategy)
    ws = RunWorkspace(deps.workspaces_root, run.project_id, run.id)
    files = {p: c for p, c in ws.changed_files().items()}
    final = [c for c in deps.sandbox.calls if c.kind == "main"][-1]
    result = {"status": outcome.status, "coverage": outcome.values["test_report"]
              .criteria_coverage, "levels": final.levels, "files": files,
              "cache": {r.cache_policy for r in deps.gateway.requests},
              "calls": len(deps.gateway.requests)}
    deps.conn.close()
    return result


async def test_ac_m05_14_same_task_same_validation_for_every_strategy(tmp_path):
    results = {s: await _run(tmp_path, s) for s in ("sequential", "adaptive", "parallel")}
    base = results["parallel"]
    assert base["status"] == RunStatus.done
    for name, result in results.items():
        assert result["status"] == RunStatus.done, name
        assert result["levels"] == base["levels"] == ["compile", "import", "lint", "contract",
                                                      "acceptance"]
        assert result["coverage"] == base["coverage"], name
        assert result["files"] == base["files"], name
        assert result["calls"] == base["calls"] == 6, name
    assert results["sequential"]["cache"] == {"never"}                    # cache off
    assert results["parallel"]["cache"] == {"deterministic"}


@pytest.mark.parametrize("strategy,expected", [
    ("sequential", ["analyst", "architect", "qa_criteria", "developer"]),
    ("adaptive", ["developer"]),
])
async def test_sequential_runs_every_agent_adaptive_skips_by_route(tmp_path, strategy,
                                                                   expected):
    deps = mock_deps(tmp_path, sandbox=FakeSandbox())
    try:
        _, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                       key="LM", strategy=strategy)
        assert outcome.status == RunStatus.done
        prompts = [r.prompt_version.split("@")[0] for r in deps.gateway.requests]
        assert prompts == expected
        skipped = outcome.values["skipped_agents"]
        assert (skipped == []) == (strategy == "sequential")
    finally:
        deps.conn.close()


async def test_no_cache_gateway_rewrites_the_cache_policy():
    seen = []

    class Inner:
        budget = "tracker"

        async def call(self, request):
            seen.append(request.cache_policy)
            return "ok"

    from factory.schemas.llm import LLMRequest, Message

    gw = NoCacheGateway(Inner())
    request = LLMRequest(agent="analyst", messages=[Message(role="user", content="x")],
                         max_tokens=10, prompt_version="v1", run_id="r", ticket_key=None)
    assert await gw.call(request) == "ok" and seen == ["never"] and gw.budget == "tracker"
