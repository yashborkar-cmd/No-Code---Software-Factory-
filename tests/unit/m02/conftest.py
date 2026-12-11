"""Shared fixtures for M02 unit tests."""

from pathlib import Path

import pytest

from factory.core.policy import Features
from factory.sandbox.profiles import LanguageRegistry

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = REPO_ROOT / "config"
FIXTURES = REPO_ROOT / "fixtures" / "sandbox"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def registry() -> LanguageRegistry:
    """Shipped profiles with every flag off."""
    return LanguageRegistry(CONFIG_DIR, Features())


@pytest.fixture
def all_flags_registry() -> LanguageRegistry:
    return LanguageRegistry(CONFIG_DIR, Features(java_profile=True, csharp_profile=True))


def make_profile(language: str, project_id: str = "p1", **overrides):
    """A ProjectProfile as M03 would produce it."""
    from factory.schemas import utcnow
    from factory.schemas.project import ProjectProfile

    data = {"project_id": project_id, "fingerprint": "abc123", "language": language,
            "framework": None, "package_manager": None, "install_command": None,
            "build_command": None, "test_command": None, "start_command": None,
            "entry_points": [], "file_count": 3, "outline": "", "symbol_index_path": "",
            "database": None, "baseline": None, "mode": "full", "created_at": utcnow()}
    data.update(overrides)
    return ProjectProfile(**data)


def copy_project(fixtures: Path, name: str, dest: Path) -> Path:
    import shutil

    target = dest / name
    shutil.copytree(fixtures / "projects" / name, target)
    return target
