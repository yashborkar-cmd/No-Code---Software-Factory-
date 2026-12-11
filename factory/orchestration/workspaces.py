"""Run and task workspaces, patch sets and green snapshots.

- Run workspace: a copy of the project's `base/` at `runs/<run_id>/main/`.
- Task workspace: a copy of `main/` at the task's start, `runs/<run_id>/tasks/<task_id>/`.
  Agent code changes apply only inside it (`safe_join`).
- Patch set: per task, the files it changed with their content before (in the `main/` it
  started from) and after. Applying = writing those files; when `main/` changed the same
  file meanwhile, a line-based three-way merge decides, and overlap is a conflict.
- Snapshots: every merge keeps the pre-image of the files it touched
  (`snapshots/<n>/manifest.json`); reverting to the last green state undoes merges in
  reverse order. Cheap, and enough for bisect and rollback.
"""

from __future__ import annotations

import json
import shutil
from difflib import SequenceMatcher
from pathlib import Path

from pydantic import BaseModel

from factory.agents.types import OutputRejected
from factory.core.errors import ContractError
from factory.core.paths import check_id, safe_join, task_workspace_dir, workspace_dir
from factory.onboarding.files import HEAVY_DIRS, walk
from factory.onboarding.sources import base_dir, copy_workspace
from factory.schemas.code import CodeChange


class FilePatch(BaseModel):
    before: str | None          # None: the file did not exist
    after: str


class PatchSet(BaseModel):
    task_id: str
    files: dict[str, FilePatch] = {}

    @property
    def paths(self) -> list[str]:
        return sorted(self.files)


class MergeResult(BaseModel):
    applied: list[str] = []
    conflicts: list[str] = []
    preimage: dict[str, str | None] = {}

    @property
    def ok(self) -> bool:
        return not self.conflicts


# ---- three-way merge ----------------------------------------------------------------

def _hunks(base: list[str], other: list[str]) -> list[tuple[int, int, list[str]]]:
    matcher = SequenceMatcher(None, base, other, autojunk=False)
    return [(i1, i2, other[j1:j2]) for tag, i1, i2, j1, j2 in matcher.get_opcodes()
            if tag != "equal"]


def merge3(base: str | None, ours: str | None, theirs: str | None) -> str | None:
    """Merge `theirs` (the task's version) into `ours` (current main) relative to `base`.
    None on conflict: both sides touched the same or adjacent lines differently."""
    if ours == theirs:
        return ours
    if base == ours:
        return theirs
    if base == theirs:
        return ours
    if base is None or ours is None or theirs is None:
        return None
    b = base.splitlines(keepends=True)
    ours_h = _hunks(b, ours.splitlines(keepends=True))
    theirs_h = _hunks(b, theirs.splitlines(keepends=True))
    merged: list[tuple[int, int, list[str]]] = list(ours_h)
    for t in theirs_h:
        if t in ours_h:
            continue                       # the same change on both sides
        if any(t[0] <= o[1] and o[0] <= t[1] for o in ours_h):
            return None
        merged.append(t)
    lines = list(b)
    for i1, i2, replacement in sorted(merged, key=lambda h: (h[0], h[1]), reverse=True):
        lines[i1:i2] = replacement
    return "".join(lines)


# ---- files ----------------------------------------------------------------------------

def read_file(root: Path, relative: str) -> str | None:
    path = safe_join(root, relative)
    if not path.is_file():
        return None
    return path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")


def write_file(root: Path, relative: str, content: str | None) -> None:
    """Write with LF line endings; `None` deletes the file."""
    path = safe_join(root, relative)
    if content is None:
        if path.is_file():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def _remove_tree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)


# ---- the run workspace ----------------------------------------------------------------

class RunWorkspace:
    def __init__(self, workspaces_root: Path, project_id: str, run_id: str) -> None:
        self.root = Path(workspaces_root)
        self.project_id = project_id
        self.run_id = run_id
        self.base = base_dir(project_id, self.root)
        self.run_dir = workspace_dir(project_id, run_id, root=self.root)
        self.main = self.run_dir / "main"
        self.patches = self.run_dir / "patches"
        self.snapshots = self.run_dir / "snapshots"
        self.state = self.run_dir / "state"

    # ---- copies --------------------------------------------------------------------
    def ensure_main(self) -> Path:
        if not self.main.is_dir():
            if not self.base.is_dir():
                raise ContractError(f"project {self.project_id} has no onboarded base/")
            self.run_dir.mkdir(parents=True, exist_ok=True)
            copy_workspace(self.base, self.main)
        return self.main

    def task_dir(self, task_id: str) -> Path:
        return task_workspace_dir(self.project_id, self.run_id, task_id, root=self.root)

    def start_task(self, task_id: str, *, carry_patch: bool = False) -> Path:
        """A fresh task workspace copied from the current `main/`. With `carry_patch`,
        the task's own patch set is re-applied on top (a fix after its merge was
        reverted); otherwise the patch set is reset."""
        target = self.task_dir(task_id)
        _remove_tree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_workspace(self.ensure_main(), target)
        patch = self.load_patch(task_id) if carry_patch else PatchSet(task_id=task_id)
        rebased = PatchSet(task_id=task_id)
        for path, fp in patch.files.items():
            before = read_file(self.main, path)
            write_file(target, path, fp.after)
            rebased.files[path] = FilePatch(before=before, after=fp.after)
        self.save_patch(rebased)
        return target

    def quarantine(self, task_id: str) -> Path | None:
        """Move a task workspace aside (after a sandbox violation)."""
        source = self.task_dir(task_id)
        if not source.is_dir():
            return None
        target = self.run_dir / "quarantine" / f"{check_id(task_id, 'task id')}"
        _remove_tree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        source.replace(target)
        return target

    # ---- changes and patch sets ----------------------------------------------------
    def apply_change(self, task_id: str, change: CodeChange) -> list[str]:
        """Write a `CodeChange` into the task workspace and extend the task's patch set.
        An edit whose SEARCH text is not found exactly once raises `OutputRejected`."""
        workspace = self.task_dir(task_id)
        patch = self.load_patch(task_id)
        updated: dict[str, str] = {}
        for block in change.files:
            updated[block.path] = block.content
        for edit in change.edits:
            current = updated.get(edit.path, read_file(workspace, edit.path))
            if current is None or current.count(edit.search) != 1:
                raise OutputRejected(f"edit for {edit.path}: search text not found once")
            updated[edit.path] = current.replace(edit.search, edit.replace, 1)
        for path, content in updated.items():
            if path not in patch.files:
                patch.files[path] = FilePatch(before=read_file(workspace, path), after=content)
            else:
                patch.files[path] = patch.files[path].model_copy(update={"after": content})
            write_file(workspace, path, content)
        self.save_patch(patch)
        return sorted(updated)

    def _patch_path(self, task_id: str) -> Path:
        return safe_join(self.patches, f"{check_id(task_id, 'task id')}.json")

    def load_patch(self, task_id: str) -> PatchSet:
        path = self._patch_path(task_id)
        if not path.is_file():
            return PatchSet(task_id=task_id)
        return PatchSet.model_validate_json(path.read_text(encoding="utf-8"))

    def save_patch(self, patch: PatchSet) -> None:
        self.patches.mkdir(parents=True, exist_ok=True)
        self._patch_path(patch.task_id).write_bytes(patch.model_dump_json().encode())

    # ---- merging ---------------------------------------------------------------------
    def apply_patch(self, patch: PatchSet) -> MergeResult:
        """Apply a patch set onto `main/`, all files or none."""
        result = MergeResult()
        planned: dict[str, str] = {}
        for path, fp in sorted(patch.files.items()):
            current = read_file(self.main, path)
            merged = merge3(fp.before, current, fp.after)
            if merged is None:
                result.conflicts.append(path)
            elif merged != current:
                planned[path] = merged
                result.preimage[path] = current
        if result.conflicts:
            result.preimage = {}
            return result
        for path, content in planned.items():
            write_file(self.main, path, content)
        result.applied = sorted(planned)
        return result

    def restore(self, preimage: dict[str, str | None]) -> None:
        for path, content in preimage.items():
            write_file(self.main, path, content)

    # ---- snapshots (undo log) ------------------------------------------------------
    def _log_path(self) -> Path:
        return self.snapshots / "log.json"

    def merge_log(self) -> dict:
        path = self._log_path()
        if not path.is_file():
            return {"merges": [], "green": 0}
        return json.loads(path.read_text(encoding="utf-8"))

    def _save_log(self, log: dict) -> None:
        self.snapshots.mkdir(parents=True, exist_ok=True)
        self._log_path().write_bytes(json.dumps(log, indent=1).encode())

    def record_merge(self, task_id: str, preimage: dict[str, str | None]) -> int:
        """Keep the pre-image of one merge as snapshot `n`; returns `n`."""
        log = self.merge_log()
        number = len(log["merges"]) + 1
        folder = self.snapshots / str(number)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "manifest.json").write_bytes(json.dumps(
            {"task_id": task_id, "files": preimage}).encode())
        log["merges"].append({"n": number, "task_id": task_id})
        self._save_log(log)
        return number

    def mark_green(self) -> int:
        log = self.merge_log()
        log["green"] = len(log["merges"])
        self._save_log(log)
        return log["green"]

    def merged_since_green(self) -> list[str]:
        log = self.merge_log()
        return [m["task_id"] for m in log["merges"][log["green"]:]]

    def undo_to(self, number: int) -> list[str]:
        """Undo merges after snapshot `number`, newest first. Returns their task ids."""
        log = self.merge_log()
        undone = []
        for merge in reversed(log["merges"][number:]):
            manifest = json.loads((self.snapshots / str(merge["n"]) / "manifest.json")
                                  .read_text(encoding="utf-8"))
            self.restore(manifest["files"])
            shutil.rmtree(self.snapshots / str(merge["n"]))
            undone.append(merge["task_id"])
        log["merges"] = log["merges"][:number]
        log["green"] = min(log["green"], number)
        self._save_log(log)
        return list(reversed(undone))

    # ---- views -----------------------------------------------------------------------
    def changed_files(self) -> dict[str, str | None]:
        """Files of `main/` that differ from `base/` (content, None when deleted)."""
        skip = HEAVY_DIRS
        changed: dict[str, str | None] = {}
        main_files = {e.relative for e in walk(self.main, skip_dirs=skip, skip_env=False)}
        base_files = ({e.relative for e in walk(self.base, skip_dirs=skip, skip_env=False)}
                      if self.base.is_dir() else set())
        for rel in sorted(main_files | base_files):
            after = read_file(self.main, rel) if rel in main_files else None
            before = read_file(self.base, rel) if rel in base_files else None
            if after != before:
                changed[rel] = after
        return changed

    # ---- small state files -----------------------------------------------------------
    def save_state(self, name: str, data: dict | list) -> None:
        self.state.mkdir(parents=True, exist_ok=True)
        safe_join(self.state, f"{name}.json").write_bytes(json.dumps(data).encode())

    def load_state(self, name: str, default=None):
        path = safe_join(self.state, f"{name}.json")
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


__all__ = ["FilePatch", "MergeResult", "PatchSet", "RunWorkspace", "merge3", "read_file",
           "write_file"]
