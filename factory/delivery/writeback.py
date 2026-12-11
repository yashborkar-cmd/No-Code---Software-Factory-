"""Local write-back (flag `features.local_writeback`): put the run's changes into the
original local folder, only on an explicit user action.

- The folder must still pass `is_allowed_source`.
- A git folder: a new branch `factory/<epic-key>` with one commit; the folder goes back to the
  branch it was on. Refused when it has uncommitted changes: the working tree is never touched.
- A plain folder: every file about to change is copied first to
  `<folder>/.factory-backup/<run_id>/`, then the changes are written. A deleted file is moved
  into the backup, not removed.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from factory.core.errors import PathViolation
from factory.core.paths import check_id, is_allowed_source, safe_join
from factory.delivery.errors import DeliveryError, WritebackRefused
from factory.delivery.gitcmd import IDENTITY, git
from factory.delivery.github import branch_name
from factory.orchestration.deps import Deps
from factory.schemas.project import Project
from factory.schemas.runs import Run

BACKUP_DIR = ".factory-backup"


def _read(folder: Path, relative: str) -> str | None:
    path = safe_join(folder, relative)
    return path.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n") if (
        path.is_file()) else None


def _differing(folder: Path, changes: dict[str, str | None]) -> dict[str, str | None]:
    """Only the changes that would alter the folder."""
    return {p: c for p, c in changes.items() if _read(folder, p) != c}


def write_back(project: Project, run: Run, changes: dict[str, str | None], deps: Deps) -> dict:
    """Apply `changes` to the project's local folder. Returns what was done (no contents)."""
    source = project.source
    if source.kind.value != "local" or not source.path:
        raise WritebackRefused("only projects imported from a local folder can be written back")
    folder = Path(source.path)
    if not folder.is_dir() or not is_allowed_source(folder):
        raise WritebackRefused("the folder is missing or no longer inside the allowed roots")
    folder = folder.resolve()
    try:
        todo = _differing(folder, changes)
        if not todo:
            raise DeliveryError("the folder already matches the result; nothing to write")
        title = _epic_title(deps, run)
        if (folder / ".git").exists():
            return _write_git(folder, run, todo, title)
        return _write_plain(folder, run, todo)
    except PathViolation as exc:
        raise WritebackRefused(f"a path leaves the folder: {exc}") from exc


def _epic_title(deps: Deps, run: Run) -> str:
    try:
        return deps.tickets.get(run.epic_key).title
    except Exception:
        return run.epic_key


# ---- plain folder ---------------------------------------------------------------------

def _write_plain(folder: Path, run: Run, todo: dict[str, str | None]) -> dict:
    backup = safe_join(folder, f"{BACKUP_DIR}/{check_id(run.id, 'run id')}")
    manifest: dict[str, list[str]] = {"backed_up": [], "added": [], "deleted": []}
    for relative in sorted(todo):                                    # back up first
        current = safe_join(folder, relative)
        if not current.is_file():
            manifest["added"].append(relative)
            continue
        target = backup / "files" / relative
        if not target.exists():                       # keep the oldest copy on a re-run
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(current, target)
        manifest["backed_up"].append(relative)
    for relative, content in sorted(todo.items()):                   # then write
        path = safe_join(folder, relative)
        if content is None:
            path.unlink(missing_ok=True)              # its copy is already in the backup
            manifest["deleted"].append(relative)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
    backup.mkdir(parents=True, exist_ok=True)
    (backup / "manifest.json").write_bytes(json.dumps(manifest, indent=1).encode("utf-8"))
    return {"mode": "backup", "backup_dir": f"{BACKUP_DIR}/{run.id}",
            "written": len(todo) - len(manifest["deleted"]), "deleted": len(manifest["deleted"])}


# ---- git folder -----------------------------------------------------------------------

def _free_local_branch(folder: Path, wanted: str) -> str:
    def exists(name: str) -> bool:
        try:
            git(["show-ref", "--verify", "--quiet", f"refs/heads/{name}"], cwd=folder)
            return True
        except DeliveryError:
            return False

    name, number = wanted, 2
    while exists(name):
        name, number = f"{wanted}-{number}", number + 1
    return name


def _identity_env(folder: Path) -> dict[str, str]:
    try:
        if git(["config", "user.email"], cwd=folder) and git(["config", "user.name"],
                                                             cwd=folder):
            return {}
    except DeliveryError:
        pass
    return dict(IDENTITY)


def _write_git(folder: Path, run: Run, todo: dict[str, str | None], title: str) -> dict:
    if git(["status", "--porcelain"], cwd=folder):
        raise WritebackRefused("the folder has uncommitted changes; commit or stash them first. "
                               "Nothing was touched")
    try:
        original = git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=folder)
    except DeliveryError:
        original = git(["rev-parse", "HEAD"], cwd=folder)             # detached HEAD
    branch = _free_local_branch(folder, branch_name(run.epic_key))
    env = _identity_env(folder)
    git(["checkout", "-b", branch], cwd=folder)
    created: list[Path] = []
    try:
        for relative, content in sorted(todo.items()):
            path = safe_join(folder, relative)
            if content is None:
                path.unlink(missing_ok=True)
                continue
            if not path.exists():
                created.append(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8"))
        paths = "\0".join(sorted(todo)).encode("utf-8")
        git(["add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul"], cwd=folder,
            stdin=paths)
        git(["commit", "--no-verify", "-m", f"{run.epic_key}: {title}"], cwd=folder, env=env)
        commit = git(["rev-parse", "--short", "HEAD"], cwd=folder)
    except Exception:
        git(["checkout", "-f", original], cwd=folder)                 # our own writes only
        for path in created:
            path.unlink(missing_ok=True)
        raise
    git(["checkout", original], cwd=folder)
    return {"mode": "git", "branch": branch, "commit": commit, "written": sum(
        1 for c in todo.values() if c is not None), "deleted": sum(
        1 for c in todo.values() if c is None), "restored_to": original}


__all__ = ["BACKUP_DIR", "write_back"]
