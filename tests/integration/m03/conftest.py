"""Docker-marked M03 integration tests. They skip with a clear reason without Docker."""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = REPO_ROOT / "config"
TEMPLATES = REPO_ROOT / "templates"

_AVAILABLE: bool | None = None


def docker_available() -> bool:
    global _AVAILABLE
    if _AVAILABLE is None:
        from factory.sandbox.broker import DockerBroker

        _AVAILABLE = DockerBroker(timeout_s=5).available()
    return _AVAILABLE


@pytest.fixture(autouse=True)
def _skip_without_docker(request):
    if request.node.get_closest_marker("docker") and not docker_available():
        pytest.skip("Docker daemon not available (docker-marked test)")
