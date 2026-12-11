"""Shared fixtures for M05 tests: every test runs on the mock provider (through the real
gateway) and a `FakeSandbox`, unless it is docker-marked."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from factory.core.policy import Policy
from factory.orchestration.fakes import CONFIG_DIR, REPO_ROOT, FakeSandbox, mock_deps

FIXTURE_REPOS = REPO_ROOT / "fixtures" / "repos"
SAMPLE_REPO = FIXTURE_REPOS / "python_fastapi"

TODO_REQUEST = "Build a to-do app where I can add, list and delete to-dos."
CSV_REQUEST = "Add an endpoint to export leave requests as CSV"
BUG_REQUEST = ("The leave balance goes negative when more days are used than the allowance;"
               " it should stop at zero. Fix it.")

_AVAILABLE: bool | None = None


def docker_available() -> bool:
    global _AVAILABLE
    if _AVAILABLE is None:
        from factory.sandbox.broker import DockerBroker

        _AVAILABLE = DockerBroker(timeout_s=5).available()
    return _AVAILABLE


@pytest.fixture(autouse=True)
def _skip_without_docker(request):
    if request.node.get_closest_marker("docker") and not docker_available():
        pytest.skip("Docker daemon not available (docker-marked test)")


def _deep_update(base: dict, changes: dict) -> dict:
    out = dict(base)
    for key, value in changes.items():
        out[key] = (_deep_update(out[key], value)
                    if isinstance(value, dict) and isinstance(out.get(key), dict) else value)
    return out


def make_policy(**changes) -> Policy:
    data = yaml.safe_load((CONFIG_DIR / "policy.yaml").read_text(encoding="utf-8"))
    return Policy.model_validate(_deep_update(data, changes))


@pytest.fixture
def sandbox() -> FakeSandbox:
    return FakeSandbox()


@pytest.fixture
def deps(tmp_path: Path, sandbox: FakeSandbox):
    d = mock_deps(tmp_path, sandbox=sandbox)
    yield d
    d.conn.close()


def onboard_with_fixture_roots(deps):
    """An onboard function that allows the repository's fixture folders as local sources."""
    from factory.onboarding.service import onboard

    def run(project):
        return onboard(project, conn=deps.conn, sandbox=deps.sandbox, policy=deps.policy,
                       workspaces_root=deps.workspaces_root, allowed_roots=[FIXTURE_REPOS])
    return run
