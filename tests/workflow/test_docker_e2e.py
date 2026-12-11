"""End to end with the real sandbox (Docker): the mock provider writes the code, the
generated app and its tests run in containers (AC-M05-01 for real)."""

from __future__ import annotations

import pytest

from factory.orchestration.fakes import mock_deps
from factory.sandbox.local import LocalSandbox
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import TicketStatus
from tests.workflow.conftest import BUG_REQUEST, SAMPLE_REPO, TODO_REQUEST, run_request

pytestmark = pytest.mark.docker


def _docker_deps(tmp_path):
    deps = mock_deps(tmp_path)
    deps.sandbox = LocalSandbox(policy=deps.policy, workspaces_root=deps.workspaces_root,
                                out_root=tmp_path / "out", use_docker=True)
    return deps


async def test_new_app_runs_end_to_end_in_docker(tmp_path):
    deps = _docker_deps(tmp_path)
    try:
        run, outcome = await run_request(deps, TODO_REQUEST)
        report = outcome.values["test_report"]
        assert report.isolation == "docker"
        assert outcome.status == RunStatus.done, (report.failures, outcome.values["errors"])
        assert report.failed == 0 and report.errors == 0
        assert report.passed >= 15                    # template + contract + criteria tests
        assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "pass", "AC-3": "pass"}
        assert deps.deliveries.get(run.id).pass_rate == 1.0
        tickets = deps.tickets.of_epic(run.project_id, run.epic_key)
        assert {t.status for t in tickets} == {TicketStatus.closed}
    finally:
        deps.conn.close()


async def test_bug_fix_runs_end_to_end_in_docker(tmp_path):
    deps = _docker_deps(tmp_path)
    try:
        _, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                       key="LM")
        report = outcome.values["test_report"]
        assert outcome.status == RunStatus.done, (report.failures, outcome.values["errors"])
        assert report.isolation == "docker" and report.failed == 0
        assert len(deps.gateway.requests) <= 2
    finally:
        deps.conn.close()
