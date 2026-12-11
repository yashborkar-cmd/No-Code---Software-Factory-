"""Shared fixtures for M03 unit tests."""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = REPO_ROOT / "config"
TEMPLATES = REPO_ROOT / "templates"
REPOS = REPO_ROOT / "fixtures" / "repos"


@pytest.fixture
def repos_dir() -> Path:
    return REPOS


def make_project(source: dict, project_id: str = "p1", key: str = "PR"):
    from factory.schemas import utcnow
    from factory.schemas.project import Project

    return Project.model_validate({"id": project_id, "key": key, "name": "Sample",
                                   "source": source, "created_at": utcnow()})


def tree_digest(root: Path) -> dict[str, tuple[int, str]]:
    """Relative path -> (size, sha256) for every file under `root` (checksum helper)."""
    import hashlib

    result: dict[str, tuple[int, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            result[path.relative_to(root).as_posix()] = (len(data),
                                                         hashlib.sha256(data).hexdigest())
    return result
