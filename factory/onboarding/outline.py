"""Compact repository outline for prompts (at most about 300 tokens, 1,200 characters).

Deterministic from the detection, the code index and the database profile: language and
framework, top-level folders with one-line roles, entry points, routes, code areas, test
layout and database tables. Redacted before it leaves onboarding.
"""

from __future__ import annotations

import posixpath
from collections import Counter
from pathlib import Path

from factory.core.redaction import redact
from factory.onboarding.detect import Detection
from factory.onboarding.files import ANALYSIS_SKIP_DIRS, walk
from factory.onboarding.index import CodeIndex
from factory.schemas.project import DatabaseProfile

MAX_CHARS = 1200

_ROLES = {
    "tests": "tests", "test": "tests", "__tests__": "tests", "spec": "tests",
    "src": "source code", "app": "application code", "lib": "library code",
    "api": "API code", "server": "server code", "client": "client code", "web": "web layer",
    "routers": "HTTP handlers", "routes": "HTTP handlers", "controllers": "HTTP handlers",
    "models": "data models", "model": "data models", "entities": "data models",
    "services": "business logic", "service": "business logic",
    "static": "static assets", "public": "static assets", "wwwroot": "static assets",
    "templates": "templates", "views": "templates",
    "migrations": "database migrations", "prisma": "database schema", "db": "database",
    "data": "data", "config": "configuration", "settings": "configuration",
    "docs": "documentation", "scripts": "scripts", "docker": "container files",
}
_TEST_HINTS = ("test", "tests", "__tests__", "spec")


def _top_folders(base: Path) -> list[tuple[str, int, Counter]]:
    counts: dict[str, int] = {}
    kinds: dict[str, Counter] = {}
    for entry in walk(base, skip_dirs=ANALYSIS_SKIP_DIRS, skip_env=True):
        if "/" not in entry.relative:
            continue
        top = entry.relative.split("/", 1)[0]
        if top.startswith("."):
            continue
        counts[top] = counts.get(top, 0) + 1
        suffix = posixpath.splitext(entry.relative)[1] or "(none)"
        kinds.setdefault(top, Counter())[suffix] += 1
    return [(name, counts[name], kinds[name]) for name in sorted(counts)]


def _role(name: str, kinds: Counter) -> str:
    role = _ROLES.get(name.lower())
    if role:
        return role
    if name.endswith(("Tests", ".Tests", "Test")):
        return "tests"
    common = ", ".join(s for s, _ in kinds.most_common(2))
    return f"files ({common})"


def _areas(index: CodeIndex) -> tuple[str, list[str]]:
    """Folders holding source files. A deep common prefix (Java and C# packages) is shown
    once instead of on every folder."""
    folders = sorted({posixpath.dirname(f.path) or "." for f in index.files
                      if not _is_test(f.path)})
    prefix = posixpath.commonpath(folders) if len(folders) > 1 and "." not in folders else ""
    if prefix.count("/") < 2:
        return "", folders
    return prefix, sorted({f[len(prefix):].strip("/") or "." for f in folders})


def _is_test(path: str) -> bool:
    parts = path.lower().split("/")
    name = parts[-1]
    return (any(p in _TEST_HINTS or p.endswith("tests") for p in parts[:-1])
            or name.startswith("test_") or ".test." in name or ".spec." in name
            or name.endswith(("_test.py", "test.java", "tests.cs")))


def _join(items: list[str], budget: int) -> str:
    """Comma-joined items that fit `budget` characters, with "+N more" when cut."""
    shown: list[str] = []
    used = 0
    for i, item in enumerate(items):
        extra = len(item) + (2 if shown else 0)
        rest = len(items) - i
        tail = len(f" (+{rest} more)") if rest > 1 else 0
        if used + extra + tail > budget and shown:
            return ", ".join(shown) + f" (+{rest} more)"
        shown.append(item)
        used += extra
    return ", ".join(shown)


def build_outline(base: Path, detection: Detection, index: CodeIndex,
                  database: DatabaseProfile | None = None, *, max_chars: int = MAX_CHARS) -> str:
    language = detection.language.value
    head = f"Language: {language}"
    if detection.framework:
        head += f" ({detection.framework})"
    if detection.package_manager:
        head += f"; package manager {detection.package_manager}"
    head += f"; mode {detection.mode.value}; {len(index.files)} source files"
    lines = [head]
    folders = [f"{name}/ {_role(name, kinds)} ({count})"
               for name, count, kinds in _top_folders(base)]
    if folders:
        lines.append("Folders: " + _join(folders, 260))
    if detection.entry_points:
        lines.append("Entry points: " + _join(detection.entry_points, 160))
    prefix, areas = _areas(index)
    if areas:
        label = f"Code areas (in {prefix})" if prefix else "Code areas"
        lines.append(f"{label}: " + _join(areas, 160))
    if index.routes:
        routes = sorted({f"{r.method} {r.path}" for r in index.routes},
                        key=lambda r: (r.split(" ", 1)[1], r))
        lines.append(f"Routes ({len(routes)}): " + _join(routes, 300))
    tests = sorted({f.path for f in index.files if _is_test(f.path)})
    if tests:
        dirs = sorted({posixpath.dirname(t) or "." for t in tests})
        noun = "file" if len(tests) == 1 else "files"
        lines.append(f"Tests: {len(tests)} {noun} in " + _join(dirs, 120))
    else:
        lines.append("Tests: none found")
    if database and database.tables:
        names = [t.name for t in database.tables]
        lines.append(f"Database ({database.engine}, {database.source}): " + _join(names, 200))
    text = redact("\n".join(lines), "file").text
    if len(text) > max_chars:
        text = text[: max_chars - 4].rsplit("\n", 1)[0] + "\n..."
    return text
