"""Docker-marked M03 integration tests. They skip with a clear reason without Docker."""

from __future__ import annotations

import os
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
    # M03_LIVE_POSTGRES_URL: a Postgres server is provided, so the live test needs no daemon.
    provided = request.node.get_closest_marker("docker") and os.environ.get(
        "M03_LIVE_POSTGRES_URL") and "live_postgres" in request.node.nodeid
    if request.node.get_closest_marker("docker") and not provided and not docker_available():
        pytest.skip("Docker daemon not available (docker-marked test)")
