"""Safe path handling. Every path built from untrusted input goes through here.

The checks are host-independent: a path is rejected if it would be unsafe on
Windows *or* POSIX (drive letters, UNC prefixes, leading slashes, `..`).
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from factory.core.errors import PathViolation

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _check_relative(relative: str) -> list[str]:
    if not isinstance(relative, str) or not relative.strip():
        raise PathViolation("empty path")
    if "\x00" in relative:
        raise PathViolation("path contains a NUL byte")
    win = PureWindowsPath(relative)
    if win.drive or win.root or PurePosixPath(relative).is_absolute():
        raise PathViolation(f"absolute path not allowed: {relative!r}")
    parts = [p for p in re.split(r"[\\/]+", relative) if p not in ("", ".")]
    if ".." in parts:
        raise PathViolation(f"parent reference not allowed: {relative!r}")
    if any(":" in p for p in parts):
        raise PathViolation(f"drive or stream marker not allowed: {relative!r}")
    if not parts:
        raise PathViolation(f"path points at the root: {relative!r}")
    return parts


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def safe_join(root: Path | str, relative: str) -> Path:
    """Join `relative` under `root`, refusing anything that escapes it.

    Rejects absolute paths, drive letters, UNC paths, `..` components and
    symlinks (anywhere along the path) that resolve outside the root.
    """
    parts = _check_relative(relative)
    base = Path(root).resolve()
    candidate = base.joinpath(*parts)
    if not _is_within(candidate.resolve(), base):
        raise PathViolation(f"path leaves its root: {relative!r}")
    return candidate


def is_safe_relative(relative: str) -> bool:
    """True when `relative` is a clean relative path (no root needed)."""
    try:
        _check_relative(relative)
    except PathViolation:
        return False
    return True


def is_allowed_source(path: Path | str, allowed_roots: list[Path] | None = None) -> bool:
    """True when a local project source lies inside one of the allowed roots.

    `allowed_roots` defaults to `FACTORY_ALLOWED_ROOTS`. With no roots configured,
    no local folder is allowed (most restrictive default). The factory's own data
    and workspaces folders are never allowed as sources.
    """
    from factory.core.settings import get_settings

    settings = get_settings()
    roots = settings.allowed_roots if allowed_roots is None else allowed_roots
    try:
        target = Path(path).resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    for forbidden in (settings.factory_data_dir, settings.factory_workspaces_dir):
        if _is_within(target, Path(forbidden).resolve()):
            return False
    return any(_is_within(target, Path(root).resolve()) for root in roots)


def check_id(value: str, what: str = "id") -> str:
    """Validate an id used as a path segment."""
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise PathViolation(f"invalid {what}: {value!r}")
    return value


def workspace_dir(project_id: str, run_id: str | None = None, *,
                  root: Path | None = None) -> Path:
    """`<workspaces>/<project_id>` or `<workspaces>/<project_id>/runs/<run_id>`."""
    from factory.core.settings import get_settings

    base = Path(root) if root is not None else get_settings().factory_workspaces_dir
    path = safe_join(base, check_id(project_id, "project id"))
    if run_id is not None:
        path = safe_join(path, f"runs/{check_id(run_id, 'run id')}")
    return path


def task_workspace_dir(project_id: str, run_id: str, task_id: str, *,
                       root: Path | None = None) -> Path:
    """Per-task workspace: `<workspaces>/<project_id>/runs/<run_id>/tasks/<task_id>`."""
    run = workspace_dir(project_id, run_id, root=root)
    return safe_join(run, f"tasks/{check_id(task_id, 'task id')}")


def data_path(relative: str, *, root: Path | None = None) -> Path:
    """A path under `FACTORY_DATA_DIR`."""
    from factory.core.settings import get_settings

    return safe_join(Path(root) if root is not None else get_settings().factory_data_dir, relative)
