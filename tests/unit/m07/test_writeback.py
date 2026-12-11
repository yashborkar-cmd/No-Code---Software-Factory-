"""T07-06 (AC-M07-05, AC-M07-08): local write-back to a git folder or a plain folder."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from factory.core.settings import get_settings
from factory.delivery import build_delivery
from factory.delivery.actions import write_back_for_run
from factory.delivery.errors import DeliveryError, OutgoingBlocked, WritebackRefused
from factory.delivery.writeback import write_back
from factory.storage.repos import EventLog

from .conftest import FAKE_KEY, git, make_run, passing, with_features, write

ORIGINAL = {"app/main.py": "print(1)\n", "README.md": "# app\n", "old.txt": "old\n"}
RESULT = {"app/main.py": "print(1)\nprint(2)\n", "README.md": "# app\n", "new.py": "NEW = 1\n"}


@pytest.fixture
def allowed(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "allowed"
    root.mkdir()
    monkeypatch.setenv("FACTORY_ALLOWED_ROOTS", str(root))
    get_settings.cache_clear()
    return root


def local_run(deps, allowed, *, git_repo: bool, result=None, name="proj"):
    folder = allowed / name
    for rel, text in ORIGINAL.items():
        write(folder, rel, text)
    if git_repo:
        git(folder, "init", "-q", "-b", "main")
        git(folder, "add", "-A")
        git(folder, "-c", "user.email=a@b.invalid", "-c", "user.name=A", "commit", "-q",
            "-m", "start")
    with_features(deps, local_writeback=True)
    run, state = make_run(deps, kind="local", path=folder, base=ORIGINAL,
                          main=result if result is not None else RESULT)
    state["test_report"] = passing()
    build_delivery(run.id, state, deps)
    return folder, run


def tree(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): p.read_text() for p in sorted(folder.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(folder).parts}


# ---- git folder -------------------------------------------------------------------------

def test_ac_m07_05_git_folder_gets_a_new_branch_with_one_commit(deps, allowed):
    folder, run = local_run(deps, allowed, git_repo=True)
    before = git(folder, "rev-parse", "main")
    result = write_back_for_run(deps, run.id, confirm=True)
    branch = f"factory/{deps.runs.get(run.id).epic_key.lower()}"
    assert result["mode"] == "git" and result["branch"] == branch
    assert git(folder, "rev-parse", f"{branch}~1") == before
    assert git(folder, "log", "-1", "--format=%s", branch).endswith(": Add notes")
    assert git(folder, "show", f"{branch}:app/main.py") == "print(1)\nprint(2)"
    assert git(folder, "show", f"{branch}:new.py") == "NEW = 1"
    assert "old.txt" not in git(folder, "ls-tree", "-r", "--name-only", branch).split()
    # the user's branch and working tree are exactly as they were
    assert git(folder, "rev-parse", "main") == before
    assert git(folder, "branch", "--show-current") == "main"
    assert tree(folder) == ORIGINAL
    assert git(folder, "status", "--porcelain") == ""
    events = [e for e in EventLog(deps.conn).since(run.project_id)
              if e.kind == "delivery.write_back"]
    assert events and events[0].data["branch"] == branch and events[0].data["mode"] == "git"


def test_ac_m07_05_uncommitted_changes_refuse_and_nothing_is_touched(deps, allowed):
    folder, run = local_run(deps, allowed, git_repo=True)
    write(folder, "README.md", "# edited by hand\n")
    with pytest.raises(WritebackRefused, match="uncommitted"):
        write_back_for_run(deps, run.id, confirm=True)
    assert git(folder, "branch", "--list").split() == ["*", "main"]
    assert (folder / "README.md").read_text() == "# edited by hand\n"
    assert not (folder / "new.py").exists()
    failed = [e for e in EventLog(deps.conn).since(run.project_id)
              if e.kind == "delivery.action_failed"]
    assert failed and "uncommitted" in failed[0].data["reason"]


def test_untracked_files_count_as_uncommitted(deps, allowed):
    folder, run = local_run(deps, allowed, git_repo=True)
    write(folder, "scratch.txt", "mine\n")
    with pytest.raises(WritebackRefused):
        write_back_for_run(deps, run.id, confirm=True)


def test_existing_factory_branch_gets_a_suffix(deps, allowed):
    folder, run = local_run(deps, allowed, git_repo=True)
    wanted = f"factory/{deps.runs.get(run.id).epic_key.lower()}"
    git(folder, "branch", wanted)
    assert write_back_for_run(deps, run.id, confirm=True)["branch"] == f"{wanted}-2"


# ---- plain folder -----------------------------------------------------------------------

def test_ac_m07_05_plain_folder_is_backed_up_before_files_are_written(deps, allowed):
    folder, run = local_run(deps, allowed, git_repo=False)
    result = write_back_for_run(deps, run.id, confirm=True)
    backup = folder / ".factory-backup" / run.id
    assert result["mode"] == "backup" and result["backup_dir"] == f".factory-backup/{run.id}"
    assert (backup / "files/app/main.py").read_text() == "print(1)\n"      # the original
    assert (folder / "app/main.py").read_text() == "print(1)\nprint(2)\n"  # the result
    assert (folder / "new.py").read_text() == "NEW = 1\n"
    assert not (folder / "old.txt").exists()                               # deleted ...
    assert (backup / "files/old.txt").read_text() == "old\n"               # ... but kept
    manifest = json.loads((backup / "manifest.json").read_text())
    assert manifest == {"backed_up": ["app/main.py", "old.txt"], "added": ["new.py"],
                        "deleted": ["old.txt"]}
    assert (folder / "README.md").read_text() == "# app\n"                 # untouched


def test_plain_folder_rerun_has_nothing_to_write_and_keeps_the_oldest_backup(deps, allowed):
    folder, run = local_run(deps, allowed, git_repo=False)
    write_back_for_run(deps, run.id, confirm=True)
    with pytest.raises(DeliveryError, match="nothing to write"):
        write_back_for_run(deps, run.id, confirm=True)
    backup = folder / ".factory-backup" / run.id / "files/app/main.py"
    assert backup.read_text() == "print(1)\n"


# ---- refusals ---------------------------------------------------------------------------

def test_needs_the_flag_and_an_explicit_confirmation(deps, allowed):
    folder, run = local_run(deps, allowed, git_repo=False)
    with pytest.raises(WritebackRefused, match="confirmation"):
        write_back_for_run(deps, run.id, confirm=False)
    with_features(deps, local_writeback=False)
    with pytest.raises(WritebackRefused, match="turned off"):
        write_back_for_run(deps, run.id, confirm=True)
    assert tree(folder) == ORIGINAL


def test_folder_must_still_be_an_allowed_source(deps, allowed, monkeypatch):
    folder, run = local_run(deps, allowed, git_repo=False)
    monkeypatch.setenv("FACTORY_ALLOWED_ROOTS", str(allowed / "elsewhere"))
    get_settings.cache_clear()
    with pytest.raises(WritebackRefused, match="allowed roots"):
        write_back_for_run(deps, run.id, confirm=True)
    assert tree(folder) == ORIGINAL


def test_only_local_projects_can_be_written_back(deps, allowed):
    with_features(deps, local_writeback=True)
    run, state = make_run(deps)                                   # a "new" project
    state["test_report"] = passing()
    build_delivery(run.id, state, deps)
    with pytest.raises(WritebackRefused, match="local folder"):
        write_back_for_run(deps, run.id, confirm=True)


def test_a_path_leaving_the_folder_is_refused(deps, allowed):
    _folder, run = local_run(deps, allowed, git_repo=False)
    project = deps.projects.get(run.project_id)
    with pytest.raises(WritebackRefused, match="leaves the folder"):
        write_back(project, run, {"../evil.txt": "x"}, deps)
    assert not (allowed / "evil.txt").exists()


# ---- AC-M07-08 ----------------------------------------------------------------------------

@pytest.mark.parametrize("git_repo", [True, False])
def test_ac_m07_08_introduced_secret_blocks_write_back(deps, allowed, git_repo):
    result = {**RESULT, "app/cfg.py": f'API_KEY = "{FAKE_KEY}"\n'}
    folder, run = local_run(deps, allowed, git_repo=git_repo, result=result)
    assert "unsafe" in [lb.value for lb in deps.deliveries.get(run.id).labels]
    with pytest.raises(OutgoingBlocked):
        write_back_for_run(deps, run.id, confirm=True)
    assert tree(folder) == ORIGINAL
    if git_repo:
        assert git(folder, "branch", "--list").split() == ["*", "main"]
    else:
        assert not (folder / ".factory-backup").exists()
    blocked = [e for e in EventLog(deps.conn).since(run.project_id)
               if e.kind == "delivery.blocked"]
    assert blocked and FAKE_KEY not in repr([e.data for e in EventLog(deps.conn).since(
        run.project_id)])
