"""File walking shared by onboarding: exclusions, sizes, text detection.

One walker decides which files of a project count, so the copy, the fingerprint, the
index and the secret scan all agree. Symlinks and Windows junctions are never followed.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

# Folders never copied from a local source (dependencies, build output, VCS internals).
EXCLUDED_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "bin", "obj", "target",
                           "dist", "build", "__pycache__"})
# Folders skipped by `copy_workspace`: restored by the install step or not needed.
HEAVY_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", ".factory",
                        ".pytest_cache", ".mypy_cache", ".ruff_cache"})
# Folders skipped by analysis (index, outline, scan) in addition to EXCLUDED_DIRS.
ANALYSIS_SKIP_DIRS = EXCLUDED_DIRS | HEAVY_DIRS | {".idea", ".vscode", "coverage", ".next"}

TEXT_SNIFF_BYTES = 4096


def is_env_file(name: str) -> bool:
    """`.env`, `.env.local`, `.env.production`, ... (never copied from a local folder)."""
    return name == ".env" or name.startswith(".env.")


def is_link(path: Path) -> bool:
    """A symlink or a Windows junction (never followed)."""
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction and isjunction(path))


@dataclass(frozen=True)
class FileEntry:
    relative: str          # POSIX-style path relative to the root
    size: int
    mtime_ns: int


def walk(root: Path, *, skip_dirs: frozenset[str] | set[str] = EXCLUDED_DIRS,
         skip_env: bool = True, max_file_bytes: int | None = None,
         exclude: list[Path] | None = None) -> Iterator[FileEntry]:
    """Files under `root` in a stable order, skipping excluded folders, links, `.env*`
    files (when `skip_env`) and files larger than `max_file_bytes`. `exclude` lists folders
    never entered (for example the factory's own workspaces inside a copied source)."""
    root = Path(root)
    excluded = {Path(p).resolve() for p in exclude or []}
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            children = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        subdirs: list[Path] = []
        for entry in children:
            path = Path(entry.path)
            if is_link(path):
                continue
            if entry.is_dir(follow_symlinks=False):
                if entry.name in skip_dirs:
                    continue
                if excluded and path.resolve() in excluded:
                    continue
                subdirs.append(path)
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            if skip_env and is_env_file(entry.name):
                continue
            stat = entry.stat(follow_symlinks=False)
            if max_file_bytes is not None and stat.st_size > max_file_bytes:
                continue
            yield FileEntry(path.relative_to(root).as_posix(), stat.st_size, stat.st_mtime_ns)
        stack.extend(reversed(subdirs))


def is_text_file(path: Path) -> bool:
    """Heuristic: no NUL byte in the first few KB and decodable as UTF-8 (lenient)."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(TEXT_SNIFF_BYTES)
    except OSError:
        return False
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        # A multi-byte character cut at the sniff boundary is still text.
        return exc.start >= len(head) - 3
    return True


def read_text(path: Path) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def long_path(path: Path) -> str:
    r"""On Windows, the `\\?\` form of long absolute paths so deep trees copy."""
    text = str(Path(path).resolve())
    if os.name == "nt" and len(text) > 240 and not text.startswith("\\\\?\\"):
        return "\\\\?\\" + text
    return text
