"""Docker-marked M02 integration tests. They skip with a clear reason without Docker."""

from pathlib import Path

import pytest

from factory.sandbox.broker import DockerBroker

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = REPO_ROOT / "config"
FIXTURES = REPO_ROOT / "fixtures" / "sandbox"

_AVAILABLE: bool | None = None


def docker_available() -> bool:
    global _AVAILABLE
    if _AVAILABLE is None:
        _AVAILABLE = DockerBroker(timeout_s=5).available()
    return _AVAILABLE


@pytest.fixture(autouse=True)
def _skip_without_docker(request):
    if request.node.get_closest_marker("docker") and not docker_available():
        pytest.skip("Docker daemon not available (docker-marked test)")


@pytest.fixture(scope="session")
def broker() -> DockerBroker:
    return DockerBroker()


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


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
