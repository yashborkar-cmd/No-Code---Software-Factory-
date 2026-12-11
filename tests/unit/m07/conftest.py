"""Shared M07 helpers: workspaces on disk, fake secrets, a policy and a database."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from factory.core.policy import Policy, load_policy
from factory.core.settings import get_settings

ROOT = Path(__file__).resolve().parents[3]
FAKE_KEY = "sk-FAKEtestKey0123456789abcdefABCDEF"
OLD_KEY = "ghp_FAKE0123456789abcdefghijklmnopqrstuv"


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch, tmp_path):
    for name in ("LLM_API_KEY", "GITHUB_TOKEN", "SLACK_WEBHOOK_URL", "GITHUB_API_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FACTORY_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def policy() -> Policy:
    return load_policy(ROOT / "config" / "policy.yaml")


def write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                            check=True, env={**__import__("os").environ,
                                              "GIT_TERMINAL_PROMPT": "0"})
    return result.stdout.strip()


# ---- a run with workspaces, built directly in the database ---------------------------------

@pytest.fixture
def deps(tmp_path):
    from factory.orchestration.fakes import FakeSandbox, mock_deps

    d = mock_deps(tmp_path, sandbox=FakeSandbox())
    yield d
    d.conn.close()


def make_run(deps, *, route: str = "feature", base: dict | None = None, main: dict | None = None,
             kind: str = "new", url: str | None = None, path=None, key: str = "DL",
             mode: str = "full", findings=None):
    """A project, onboarded profile, epic, run and workspaces. Returns (run, state)."""
    from factory.orchestration.runner import create_run
    from factory.orchestration.workspaces import RunWorkspace
    from factory.schemas.common import utcnow
    from factory.schemas.plan import DevTask, ImplementationPlan
    from factory.schemas.project import Project, ProjectProfile, ProjectSource
    from factory.schemas.specs import TaskProfile

    project = Project(id=f"p{key.lower()}", key=key, name=f"Project {key}",
                      source=ProjectSource(kind=kind, url=url, branch=None,
                                           path=str(path) if path else None),
                      created_at=utcnow())
    deps.projects.create(project)
    deps.projects.save_profile(ProjectProfile(
        project_id=project.id, fingerprint="abc", language="python", framework=None,
        package_manager=None, install_command=None, build_command=None, test_command=None,
        start_command="python -m app", entry_points=[], file_count=1, outline="",
        symbol_index_path="", database=None, baseline=None, mode=mode, created_at=utcnow(),
        secret_findings=findings or []))
    epic = deps.tickets.create_epic(project.id, "Add notes", "Add a notes page")
    run = create_run(deps, project.id, epic.key, strategy="parallel", preset="balanced")
    ws = RunWorkspace(deps.workspaces_root, project.id, run.id)
    for rel, text in (base if base is not None else {"app/main.py": "print(1)\n"}).items():
        write(ws.base, rel, text)
    main_files = main if main is not None else {"app/main.py": "print(1)\nprint(2)\n"}
    for rel, text in main_files.items():
        write(ws.main, rel, text)
    state = {
        "run_id": run.id, "project_id": project.id, "epic_key": epic.key,
        "request": "Add a notes page", "labels": [], "run_status": "done",
        "task_profile": TaskProfile(
            task_type="feature", complexity="simple", route=route, needs_requirements=False,
            needs_architecture=False, agents=[], parallel_groups=[], validation=[],
            classified_by="rules", confidence=1.0, reasons=[]),
        "plan": ImplementationPlan(tasks=[DevTask(
            id="T1", title="Notes", kind="backend", files=["app/main.py"], interfaces=[],
            depends_on=[], criteria_ids=[], ticket_key=None)]),
    }
    return run, state


def passing(criteria=("AC-1", "AC-2")):
    from factory.schemas.reports import TestReport

    return TestReport(passed=len(criteria), failed=0, errors=0, skipped=0, duration_s=0.1,
                      failures=[], level_reached="acceptance", isolation="docker",
                      criteria_coverage={c: "pass" for c in criteria},
                      passed_ids=[f"tests/test_a.py::test_ac_{c[3:]}" for c in criteria])


def with_features(deps, **flags):
    """Turn feature flags on for this test's deps."""
    policy = deps.policy
    deps.policy_source = policy.model_copy(
        update={"features": policy.features.model_copy(update=flags)})
    return deps


def bare_remote(tmp_path: Path, files: dict[str, str] | None = None) -> tuple[Path, str]:
    """A local bare repository with one commit on `main`. Returns (path, file:// URL)."""
    bare = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    git(seed, "config", "user.email", "t@example.invalid")
    git(seed, "config", "user.name", "T")
    for rel, text in (files or {"app/main.py": "print(1)\n", "README.md": "# app\n"}).items():
        write(seed, rel, text)
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "initial")
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    git(seed, "push", "-q", str(bare), "main")
    return bare, bare.as_uri()
