"""T00-14: project, profile and run repositories."""

from datetime import timedelta

import pytest

from factory.core.errors import ContractError
from factory.schemas import (
    BaselineResult,
    Project,
    ProjectProfile,
    ProjectSource,
    Run,
    RunStatus,
    utcnow,
)
from factory.storage.repos.projects import ProjectRepo
from factory.storage.repos.runs import RunRepo


def profile(fingerprint: str, minutes: int = 0) -> ProjectProfile:
    return ProjectProfile(
        project_id="p1", fingerprint=fingerprint, language="python", framework="fastapi",
        package_manager="pip", install_command=None, build_command=None, test_command="pytest",
        start_command=None, entry_points=["app/main.py"], file_count=3, outline="app/",
        symbol_index_path="data/index/p1.json", database=None,
        baseline=BaselineResult(passed=["a"], failed=[], errored=[], duration_s=0.5),
        mode="full", created_at=utcnow() + timedelta(minutes=minutes))


def test_project_create_get_list(tmp_db, project) -> None:
    repo = ProjectRepo(tmp_db)
    assert repo.get("p1") == project
    assert repo.get_by_key("LM") == project
    assert repo.get("missing") is None
    other = repo.create(Project(id="p2", key="BIL", name="Billing",
                                source=ProjectSource(kind="local", path="C:/src/billing"),
                                created_at=utcnow()))
    assert [p.id for p in repo.list()] == ["p1", "p2"]
    assert repo.get("p2").source == other.source


def test_project_key_unique(tmp_db, project) -> None:
    with pytest.raises(ContractError):
        ProjectRepo(tmp_db).create(Project(id="p9", key="LM", name="dup",
                                           source=ProjectSource(kind="new"), created_at=utcnow()))


def test_profiles_upsert_and_latest(tmp_db, project) -> None:
    repo = ProjectRepo(tmp_db)
    repo.save_profile(profile("aaa"))
    newer = repo.save_profile(profile("bbb", minutes=5))
    assert repo.get_profile("p1") == newer
    assert repo.get_profile("p1", "aaa").fingerprint == "aaa"
    changed = profile("aaa").model_copy(update={"file_count": 99})
    repo.save_profile(changed)
    assert repo.get_profile("p1", "aaa").file_count == 99
    assert repo.get_profile("p1", "zzz") is None


def test_runs(tmp_db, project) -> None:
    repo = RunRepo(tmp_db)
    run = repo.create(Run(id="r1", project_id="p1", epic_key="LM-1", strategy="adaptive",
                          preset="balanced", status="queued", stop_reason=None,
                          started_at=utcnow(), finished_at=None))
    assert repo.get("r1") == run
    assert repo.list_by_status(RunStatus.queued) == [run]
    finished = utcnow()
    done = repo.set_status("r1", RunStatus.partial, stop_reason="budget", finished_at=finished)
    assert done.status == RunStatus.partial
    assert done.stop_reason == "budget"
    assert done.finished_at == finished
    assert repo.list_for_project("p1") == [done]
    with pytest.raises(ContractError):
        repo.set_status("nope", RunStatus.done)
