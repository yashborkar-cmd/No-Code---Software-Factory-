"""T03-13: profile cache and the `onboard()` entry point with progress events
(AC-M03-10, AC-M03-11, AC-M03-12 event and profile fields)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from factory.core.policy import load_policy
from factory.onboarding import onboard
from factory.onboarding.index import load_index
from factory.onboarding.sources import SourceRefused
from factory.storage.db import connect
from factory.storage.migrate import migrate
from factory.storage.repos.events import EventLog
from factory.storage.repos.projects import ProjectRepo

from .conftest import CONFIG_DIR, REPOS, make_project
from .fakes import FakeSandbox, report
from .gitutil import git, make_bare_repo

STEPS = ["fetch_local", "secrets", "detect", "index", "database", "outline", "baseline",
         "done"]


@pytest.fixture
def conn(tmp_path):
    connection = connect(tmp_path / "factory.db")
    migrate(connection)
    yield connection
    connection.close()


@pytest.fixture
def env(tmp_path, conn):
    """A local project folder inside an allowed root, and the onboarding dependencies."""
    allowed = tmp_path / "allowed"
    source = allowed / "leave"
    shutil.copytree(REPOS / "python_fastapi", source)
    sandbox = FakeSandbox(report("tests.test_leaves::test_balance"))
    deps = {"conn": conn, "sandbox": sandbox, "workspaces_root": tmp_path / "ws",
            "allowed_roots": [allowed], "policy": load_policy(CONFIG_DIR / "policy.yaml")}
    return source, sandbox, deps


def _create(conn, source: dict, project_id="p1", key="LV"):
    project = make_project(source, project_id, key)
    ProjectRepo(conn).create(project)
    return project


def _events(conn, project_id="p1"):
    return EventLog(conn).since(project_id)


def _steps(conn, project_id="p1"):
    return [e.data["step"] for e in _events(conn, project_id) if e.kind == "onboarding_step"]


def test_ac_m03_11_progress_events_in_order(env, conn):
    source, _, deps = env
    project = _create(conn, {"kind": "local", "path": str(source)})
    profile = onboard(project, **deps)
    assert _steps(conn) == STEPS
    events = [e for e in _events(conn) if e.kind == "onboarding_step"]
    assert [e.id for e in events] == sorted(e.id for e in events)
    assert events[0].data["label"] == "Copying" and events[-1].data["mode"] == "full"
    assert all(e.actor == "onboarding" and e.ticket_key is None for e in events)
    assert profile.mode == "full"


def test_ac_m03_10_profile_cached_and_baseline_reused(env, conn):
    source, sandbox, deps = env
    project = _create(conn, {"kind": "local", "path": str(source)})
    first = onboard(project, **deps)
    assert len(sandbox.calls) == 1
    assert first.baseline.failed == ["tests.test_leaves::test_balance"]
    second = onboard(project, **deps)
    assert len(sandbox.calls) == 1            # no sandbox call the second time
    assert second == first
    assert _steps(conn)[-2:] == ["fetch_local", "cached"]
    assert ProjectRepo(conn).get_profile("p1", first.fingerprint) == first


def test_ac_m03_10_force_and_changed_source_rerun(env, conn):
    source, sandbox, deps = env
    project = _create(conn, {"kind": "local", "path": str(source)})
    first = onboard(project, **deps)
    onboard(project, force=True, **deps)
    assert len(sandbox.calls) == 2
    (source / "app" / "extra.py").write_text("def extra():\n    return 1\n", encoding="utf-8")
    third = onboard(project, **deps)
    assert len(sandbox.calls) == 3 and third.fingerprint != first.fingerprint
    assert (deps["workspaces_root"] / "p1" / "base" / "app" / "extra.py").is_file()


def test_profile_fields(env, conn):
    source, sandbox, deps = env
    project = _create(conn, {"kind": "local", "path": str(source)})
    profile = onboard(project, **deps)
    assert (profile.language, profile.framework, profile.package_manager) == (
        "python", "fastapi", "pip")
    assert profile.entry_points == ["app/main.py"] and profile.file_count == 9
    assert profile.database.source == "schema_files" and "departments" in profile.database.digest
    assert profile.outline.startswith("Language: python (fastapi)")
    index = load_index(profile.symbol_index_path)
    assert index.fingerprint == profile.fingerprint
    assert Path(profile.symbol_index_path).parent == (deps["workspaces_root"] / "p1" /
                                                      "index").resolve()
    workspace, project_id, levels = sandbox.calls[0]
    assert workspace == (deps["workspaces_root"] / "p1" / "base").resolve()
    assert (project_id, levels) == ("p1", ["contract", "acceptance"])


def test_ac_m03_01_github_source_onboards_and_caches_by_sha(tmp_path, conn):
    url, shas = make_bare_repo(tmp_path)
    sandbox = FakeSandbox()
    deps = {"conn": conn, "sandbox": sandbox, "workspaces_root": tmp_path / "ws"}
    project = _create(conn, {"kind": "github", "url": url, "branch": "feature"})
    profile = onboard(project, **deps)
    assert profile.fingerprint == shas["feature"]
    base = tmp_path / "ws" / "p1" / "base"
    assert git(base, "rev-parse", "HEAD") == shas["feature"]
    assert not (tmp_path / "ws" / "p1" / "staging").exists()
    assert profile.mode == "unverified" and sandbox.calls == []   # sample has no tests
    assert onboard(project, **deps) == profile
    assert _steps(conn)[0] == "fetch_github" and _steps(conn)[-1] == "cached"
    assert not (tmp_path / "ws" / "p1" / "staging").exists()


def test_new_project_from_template(tmp_path, conn):
    sandbox = FakeSandbox()
    project = _create(conn, {"kind": "new"})
    profile = onboard(project, conn=conn, sandbox=sandbox, workspaces_root=tmp_path / "ws")
    assert (profile.language, profile.framework, profile.mode) == ("python", "fastapi", "full")
    assert (tmp_path / "ws" / "p1" / "base" / "app" / "main.py").is_file()
    assert _steps(conn)[0] == "fetch_new" and len(sandbox.calls) == 1


def test_ac_m03_12_secret_findings_on_profile_and_event(tmp_path, conn):
    allowed = tmp_path / "allowed"
    shutil.copytree(REPOS / "secrets_repo", allowed / "s")
    project = _create(conn, {"kind": "local", "path": str(allowed / "s")})
    profile = onboard(project, conn=conn, sandbox=FakeSandbox(),
                      workspaces_root=tmp_path / "ws", allowed_roots=[allowed])
    assert [(f.kind.value, f.path, f.line) for f in profile.secret_findings] == [
        ("api_key", "app/client.py", 3), ("password", "config/settings.yaml", 4),
        ("connection_string", "db/schema.sql", 1)]
    [event] = [e for e in _events(conn) if e.kind == "onboarding.secrets_found"]
    assert event.data == {"counts": {"api_key": 1, "connection_string": 1, "password": 1},
                          "total": 3}
    stored = conn.execute("SELECT data FROM project_profiles").fetchone()[0]
    events = " ".join(str(e.data) for e in _events(conn))
    for value in ("sk-FAKEtestKey0123456789abcdefABCDEF", "Sunset-Lake-2026",
                  "FakePassw0rd-123"):
        assert value not in stored and value not in events


def test_ac_m03_03_refused_source_records_reason(tmp_path, conn):
    outside = tmp_path / "outside"
    outside.mkdir()
    project = _create(conn, {"kind": "local", "path": str(outside)})
    sandbox = FakeSandbox()
    with pytest.raises(SourceRefused):
        onboard(project, conn=conn, sandbox=sandbox, workspaces_root=tmp_path / "ws",
                allowed_roots=[tmp_path / "allowed"])
    [event] = [e for e in _events(conn) if e.kind == "onboarding_refused"]
    assert event.data["reason"] == "not_allowed"
    assert sandbox.calls == [] and ProjectRepo(conn).get_profile("p1") is None


def test_unverified_project_has_no_baseline(tmp_path, conn):
    allowed = tmp_path / "allowed"
    (allowed / "tool").mkdir(parents=True)
    (allowed / "tool" / "tool.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    sandbox = FakeSandbox()
    project = _create(conn, {"kind": "local", "path": str(allowed / "tool")})
    profile = onboard(project, conn=conn, sandbox=sandbox, workspaces_root=tmp_path / "ws",
                      allowed_roots=[allowed])
    assert (profile.mode, profile.baseline) == ("unverified", None)
    assert sandbox.calls == []
