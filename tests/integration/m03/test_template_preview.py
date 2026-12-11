"""T03-01: the new-project template starts as a preview unchanged (docker-marked)."""

from __future__ import annotations

import shutil

import httpx
import pytest

from .conftest import CONFIG_DIR, TEMPLATES

pytestmark = pytest.mark.docker


def test_template_starts_as_preview(tmp_path):
    from factory.core.policy import load_policy
    from factory.sandbox.broker import DockerBroker
    from factory.sandbox.preview import PreviewManager
    from factory.sandbox.profiles import LanguageRegistry
    from factory.schemas import utcnow
    from factory.schemas.project import ProjectProfile

    work = tmp_path / "template"
    shutil.copytree(TEMPLATES / "fastapi_sqlite", work,
                    ignore=shutil.ignore_patterns("__pycache__"))
    policy = load_policy(CONFIG_DIR / "policy.yaml")
    broker = DockerBroker()
    manager = PreviewManager(broker, LanguageRegistry(CONFIG_DIR, policy.features), policy)
    profile = ProjectProfile(
        project_id="m03test", fingerprint="t", language="python", framework="fastapi",
        package_manager="pip", install_command=None, build_command=None, test_command=None,
        start_command=None, entry_points=["app/main.py"], file_count=10, outline="",
        symbol_index_path="", database=None, baseline=None, mode="full", created_at=utcnow())
    handle = manager.start(work, profile, "r-m03-template")
    try:
        assert httpx.get(handle.url + "/health", timeout=10).json() == {"status": "ok"}
        assert httpx.get(handle.url + "/docs", timeout=10).status_code == 200
        assert "<html" in httpx.get(handle.url + "/", timeout=10).text
    finally:
        manager.stop(handle.id)
