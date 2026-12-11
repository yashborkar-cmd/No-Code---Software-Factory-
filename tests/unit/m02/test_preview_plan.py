"""T02-13: Dockerfile generation from the profile (no Docker)."""

import json

import pytest

from factory.core.errors import SandboxError
from factory.sandbox.preview import plan_dockerfile


def test_ac_m02_11_python_dockerfile_generated(registry, fixtures_dir):
    plan = plan_dockerfile(fixtures_dir / "previews" / "fastapi_app", registry.get("python"))
    assert plan.generated and plan.port == 8000
    assert plan.text.startswith("FROM python:3.12-slim")
    assert "--target /app/.factory/deps -r requirements.txt" in plan.text
    assert "USER 1000:1000" in plan.text
    cmd = json.loads(plan.text.split("CMD ", 1)[1])
    assert cmd == ["sh", "-c", "python -m uvicorn main:app --host 0.0.0.0 --port 8000"]


def test_ac_m02_11_node_dockerfile_generated(registry, fixtures_dir):
    plan = plan_dockerfile(fixtures_dir / "previews" / "express_app", registry.get("node"))
    assert plan.port == 3000
    assert "npm install --ignore-scripts" in plan.text
    assert "ENV NODE_ENV=production PORT=3000" in plan.text
    assert "USER node" in plan.text
    assert '"npm run start --"' in plan.text


def test_project_dockerfile_wins(registry, tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\nEXPOSE 9000\nCMD x\n",
                                         encoding="utf-8")
    plan = plan_dockerfile(tmp_path, registry.get("python"))
    assert not plan.generated and plan.port == 9000


def test_no_start_command_is_an_error(registry, tmp_path):
    (tmp_path / "tool.py").write_text("print(1)\n", encoding="utf-8")
    with pytest.raises(SandboxError, match="no start command"):
        plan_dockerfile(tmp_path, registry.get("python"))
