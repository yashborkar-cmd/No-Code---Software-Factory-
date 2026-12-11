"""T05-01: the `Deps` container and the fakes (FakeSandbox, fixture-backed agents)."""

from __future__ import annotations

import threading
from pathlib import Path

from factory.agents.classifier import Classifier
from factory.agents.types import ClassifierInput
from factory.core.interfaces import AgentContext, SandboxClient
from factory.core.policy import PolicyStore
from factory.orchestration.deps import Agents
from factory.orchestration.fakes import (
    CONFIG_DIR,
    FakeSandbox,
    RecordingGateway,
    fail_when,
    find_test_names,
    mock_deps,
)
from tests.workflow.conftest import TODO_REQUEST, make_policy

TEST_FILE = """
def test_ac_1_create():
    assert True

def test_AC_2_list():
    assert True

def test_health():
    assert True
"""


def _workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / "tests").mkdir(parents=True)
    (ws / "tests" / "test_todos.py").write_text(TEST_FILE, encoding="utf-8")
    (ws / "app.py").write_text("x = 1\n", encoding="utf-8")
    return ws


def test_fake_sandbox_is_a_sandbox_client():
    assert isinstance(FakeSandbox(), SandboxClient)


def test_fake_sandbox_passes_every_test_and_maps_criteria(tmp_path):
    ws = _workspace(tmp_path)
    report = FakeSandbox().run_checks(ws, None, ["compile", "contract", "acceptance"])
    assert (report.passed, report.failed) == (3, 0)
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "pass"}
    assert "tests/test_todos.py::test_health" in report.passed_ids
    assert find_test_names(ws) == report.passed_ids


def test_fake_sandbox_runs_no_tests_for_static_levels(tmp_path):
    report = FakeSandbox().run_checks(_workspace(tmp_path), None, ["compile", "lint"])
    assert (report.passed, report.level_reached) == (0, "lint")


def test_fake_sandbox_rules_script_failures(tmp_path):
    ws = _workspace(tmp_path)
    sandbox = FakeSandbox([fail_when("app.py", "x = 1", "tests/test_todos.py::test_ac_1_create",
                                     "boom")])
    report = sandbox.run_checks(ws, None, ["acceptance"])
    assert report.failed == 1 and report.criteria_coverage["AC-1"] == "fail"
    assert report.failures[0].fingerprint
    (ws / "app.py").write_text("x = 2\n", encoding="utf-8")
    assert sandbox.run_checks(ws, None, ["acceptance"]).failed == 0
    assert [c.kind for c in sandbox.calls] == ["main", "main"]


def test_fake_sandbox_tracks_concurrency(tmp_path):
    ws = _workspace(tmp_path)
    sandbox = FakeSandbox(delay_s=0.2)
    threads = [threading.Thread(target=sandbox.run_checks, args=(ws, None, ["compile"]))
               for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sandbox.max_active == 3 and sandbox.active == 0


async def test_mock_deps_drive_real_agents_on_the_mock_provider(deps):
    assert isinstance(deps.gateway, RecordingGateway)
    assert isinstance(deps.agents, Agents)
    ctx = AgentContext(gateway=deps.gateway, run_id="r1", ticket_key=None,
                       policy=deps.policy, profile=None)
    profile = await deps.agents.classifier.run(
        ClassifierInput(request=TODO_REQUEST, source_kind="new"), ctx)
    assert profile.route == "new_app"
    assert deps.gateway.count() == 0           # decided by rules: no LLM call
    assert isinstance(deps.agents.classifier, Classifier)


def test_deps_repositories_and_policy_sources(tmp_path):
    policy = make_policy(concurrency={"max_tasks_per_epic": 2})
    deps = mock_deps(tmp_path, policy=policy)
    try:
        assert deps.policy.concurrency.max_tasks_per_epic == 2
        assert deps.runs is deps.runs                # cached
        assert deps.checkpoint_path == tmp_path / "data" / "checkpoints.db"
        deps.policy_source = PolicyStore(CONFIG_DIR / "policy.yaml")
        assert deps.policy.concurrency.max_tasks_per_epic == 3
        deps.policy_source = lambda: policy
        assert deps.policy is policy
    finally:
        deps.conn.close()
