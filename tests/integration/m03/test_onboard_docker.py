"""T03-13: onboarding a new project runs its baseline in the real sandbox (docker-marked)."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.docker


def test_onboard_new_project_baseline_in_sandbox(tmp_path):
    from factory.core.policy import load_policy
    from factory.onboarding import onboard
    from factory.sandbox.local import LocalSandbox
    from factory.schemas import utcnow
    from factory.schemas.project import Project
    from factory.storage.db import connect
    from factory.storage.migrate import migrate
    from factory.storage.repos.projects import ProjectRepo

    from .conftest import CONFIG_DIR

    conn = connect(tmp_path / "factory.db")
    migrate(conn)
    project = Project(id="m03docker", key="MD", name="New", source={"kind": "new"},
                      created_at=utcnow())
    ProjectRepo(conn).create(project)
    policy = load_policy(CONFIG_DIR / "policy.yaml")
    workspaces = tmp_path / "ws"
    sandbox = LocalSandbox(policy=policy, workspaces_root=workspaces)
    try:
        profile = onboard(project, conn=conn, sandbox=sandbox, policy=policy,
                          workspaces_root=workspaces)
    finally:
        conn.close()
    assert profile.mode == "full"
    assert profile.baseline is not None
    assert profile.baseline.failed == [] and profile.baseline.errored == []
