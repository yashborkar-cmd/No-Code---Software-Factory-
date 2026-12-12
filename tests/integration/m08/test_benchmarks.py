"""T08-07 to T08-09 (AC-M08-05, AC-M08-06): the benchmark tasks run end to end on the mock
provider under all three strategies, and the results file keeps measured and estimated
figures apart and renders on the comparison page. No network, no Docker (`FakeSandbox`)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from benchmarks.run import STRATEGIES, main, write_results
from benchmarks.runner import Setup, check_expectations, run_cell, token_figures
from benchmarks.tasks import ROOT, load_tasks
from factory.core.policy import Policy
from factory.core.settings import get_settings
from factory.schemas.common import TokenSource, utcnow
from factory.schemas.llm import UsageRecord

TASKS = load_tasks()
BY_ID = {t.id: t for t in TASKS}


# ---- T08-07: the tasks --------------------------------------------------------------------

def test_at_least_four_tasks_with_the_specified_sources_and_validation():
    assert len(TASKS) >= 4
    py = [t for t in TASKS if t.source.path == "fixtures/repos/python_fastapi"]
    node = [t for t in TASKS if t.source.path == "fixtures/repos/node_express"]
    new = [t for t in TASKS if t.source.kind == "new"]
    assert len(py) == 2 and len(node) == 1 and len(new) == 1
    assert {t.expect.route for t in TASKS} == {"bug_fix", "feature", "new_app"}
    assert [t.complexity for t in TASKS if t.expect.route == "bug_fix"] == ["simple"]
    for task in TASKS:
        assert task.expect.changed and task.expect.contains           # fixed validation
        assert task.source.kind == "new" or task.source_path.is_dir()


def test_the_seeded_bug_has_a_failing_test_before_the_fix(tmp_path):
    """bug-fix-python: the validation test fails on the original project's code."""
    import shutil
    import subprocess
    import sys

    task = BY_ID["bug-fix-python"]
    project = tmp_path / "project"
    shutil.copytree(task.source_path, project)
    shutil.copy(ROOT / task.validation_tests / "test_balance_floor.py", project / "tests")
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                             "tests/test_balance_floor.py"], cwd=project, capture_output=True,
                            text=True, timeout=120)
    assert result.returncode != 0 and "test_balance_never_goes_below_zero" in result.stdout
    services = project / "app" / "services.py"
    services.write_text(services.read_text().replace("return allowance - used",
                                                     "return max(allowance - used, 0)"))
    fixed = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                            "tests/test_balance_floor.py"], cwd=project, capture_output=True,
                           text=True, timeout=120)
    assert fixed.returncode == 0, fixed.stdout


# ---- T08-08: every task passes under every strategy ---------------------------------------

@pytest.fixture(scope="module")
def all_results() -> list[dict]:
    async def go() -> list[dict]:
        return [await run_cell(t, s, Setup()) for t in TASKS for s in STRATEGIES]
    return asyncio.run(go())


def test_ac_m08_05_all_four_tasks_pass_under_all_three_strategies(all_results):
    assert len(all_results) == len(TASKS) * len(STRATEGIES) >= 12
    for row in all_results:
        bad = [c["check"] for c in row["checks"] if not c["ok"]]
        assert row["status"] == "done" and row["validated"], (row["task"], row["strategy"], bad)
        # a bug fix without a written spec has no acceptance criteria: the rate is unknown
        assert row["pass_rate"] in (1.0, None), (row["task"], row["strategy"])
        if row["task"] != "bug-fix-python":
            assert row["pass_rate"] == 1.0, (row["task"], row["strategy"])


def test_strategies_differ_only_in_how_much_work_they_do(all_results):
    cell = {(r["task"], r["strategy"]): r for r in all_results}
    for task in TASKS:
        seq, par = cell[(task.id, "sequential")], cell[(task.id, "parallel")]
        assert seq["calls"] >= par["calls"], task.id
        assert set(par["agents_skipped"]) >= set(seq["agents_skipped"]), task.id
    bug = {s: cell[("bug-fix-python", s)] for s in STRATEGIES}
    assert bug["sequential"]["calls"] > bug["adaptive"]["calls"] == bug["parallel"]["calls"] == 1


def test_the_cache_is_off_for_every_strategy(all_results):
    assert all(r["cache_hits"] == 0 for r in all_results)


def test_a_fresh_workspace_and_fixed_seed_make_two_runs_agree():
    task = BY_ID["feature-node-summary"]
    first = asyncio.run(run_cell(task, "parallel", Setup()))
    second = asyncio.run(run_cell(task, "parallel", Setup()))
    keys = ("status", "calls", "retries", "agents_run", "agents_skipped", "measured",
            "estimated", "pass_rate")
    assert {k: first[k] for k in keys} == {k: second[k] for k in keys}


def test_validation_names_what_failed():
    task = BY_ID["bug-fix-python"]

    class Workspace:
        def changed_files(self):
            return {"app/services.py": "return allowance - used"}
    checks = check_expectations(task, Workspace(), "feature")
    assert [c["ok"] for c in checks] == [False, True, False]


# ---- T08-09: the results file -----------------------------------------------------------------

def usage(source, tokens_in, tokens_out, cost=None, cache_hit=False):
    return UsageRecord(id="u", run_id="r", ticket_key=None, agent="developer", model="m",
                       attempt=1, input_tokens=tokens_in, output_tokens=tokens_out,
                       token_source=source, cost_usd=cost,
                       cost_source="configured_price" if cost is not None else "unknown",
                       latency_ms=1,
                       cache_hit=cache_hit, status="ok", error_type=None, created_at=utcnow())


def test_measured_and_estimated_tokens_are_never_added_together():
    figures = token_figures([usage(TokenSource.provider, 100, 50, 0.01),
                             usage(TokenSource.estimated, 30, 20),
                             usage(TokenSource.estimated, 10, 5),
                             usage(TokenSource.provider, 999, 999, 9.0, cache_hit=True)])
    assert figures["measured"] == {"calls": 1, "tokens_in": 100, "tokens_out": 50,
                                   "unknown_calls": 0, "cost_usd": 0.01}
    assert figures["estimated"] == {"calls": 2, "tokens_in": 40, "tokens_out": 25,
                                    "unknown_calls": 0}


def test_an_unknown_cost_is_none_never_zero():
    figures = token_figures([usage(TokenSource.provider, 10, 5, 0.5),
                             usage(TokenSource.provider, 10, 5, None)])
    assert figures["measured"]["cost_usd"] is None
    assert token_figures([])["measured"]["tokens_in"] is None          # nothing measured


def test_results_file_has_separate_fields_and_the_factory_commit(all_results, tmp_path):
    path = write_results(all_results, Setup(), [t.id for t in TASKS], tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["provider"] == "mock" and data["cache"] == "off" and data["preset"] == "balanced"
    assert data["factory"]["commit"] is None or len(data["factory"]["commit"]) == 40
    assert any("mock" in note for note in data["notes"])
    assert any("fake sandbox" in note for note in data["notes"])
    row = data["results"][0]
    for key in ("task", "strategy", "calls", "retries", "wall_time_s", "pass_rate", "status",
                "agents_run", "agents_skipped", "measured", "estimated"):
        assert key in row
    assert set(row["measured"]) >= {"tokens_in", "tokens_out", "cost_usd"}
    assert set(row["estimated"]) >= {"tokens_in", "tokens_out"}
    assert "cost_usd" not in row["estimated"]


def test_ac_m08_06_the_comparison_page_renders_the_results(all_results, tmp_path, monkeypatch):
    from factory.web.app import create_app

    data = tmp_path / "data"
    write_results(all_results, Setup(), [t.id for t in TASKS], data / "benchmarks")
    monkeypatch.setenv("FACTORY_DATA_DIR", str(data))
    monkeypatch.setenv("FACTORY_WORKSPACES_DIR", str(tmp_path / "ws"))
    get_settings.cache_clear()
    policy = yaml.safe_load((ROOT / "config" / "policy.yaml").read_text(encoding="utf-8"))
    policy["features"]["strategy_comparison"] = True
    Policy.model_validate(policy)
    policy_path = tmp_path / "policy.yaml"
    policy_path.write_text(yaml.safe_dump(policy), encoding="utf-8")
    try:
        with TestClient(create_app(policy_path=policy_path)) as client:
            html = client.get("/compare").text
    finally:
        get_settings.cache_clear()
    assert "sequential" in html and "parallel" in html and "adaptive" in html
    for task in TASKS:
        assert task.id in html
    assert "measured" in html.lower() and "Could not read" not in html


def test_the_cli_writes_a_file_and_exits_zero(tmp_path, capsys):
    code = main(["--tasks", "bug-fix-python", "--strategies", "adaptive,parallel",
                 "--output-dir", str(tmp_path)])
    assert code == 0
    (file,) = list(Path(tmp_path).glob("*.json"))
    assert len(json.loads(file.read_text())["results"]) == 2
    assert "wrote" in capsys.readouterr().out


def test_yaml_fixture_files_all_parse_and_have_a_matcher():
    for path in (ROOT / "fixtures" / "mock_llm").rglob("benchmark_*.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert data["response"].strip(), path.name
        assert data.get("match") or data.get("regex"), path.name       # never a catch-all
