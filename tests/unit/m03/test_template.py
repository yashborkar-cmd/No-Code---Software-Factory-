"""T03-01: the new-project template passes its own tests unchanged."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from .conftest import CONFIG_DIR, TEMPLATES

TEMPLATE = TEMPLATES / "fastapi_sqlite"


def test_template_has_required_files():
    for name in ("app/main.py", "app/db.py", "app/models.py", "app/routers/__init__.py",
                 "static/index.html", "tests/conftest.py", "requirements.txt", "Dockerfile",
                 "README.md", ".gitattributes"):
        assert (TEMPLATE / name).is_file(), name
    assert "eol=lf" in (TEMPLATE / ".gitattributes").read_text(encoding="utf-8")
    assert '"/health"' in (TEMPLATE / "app/routers/health.py").read_text(encoding="utf-8")


def test_template_files_use_lf_line_endings():
    for path in TEMPLATE.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            assert b"\r\n" not in path.read_bytes(), path


def test_template_passes_its_own_tests(tmp_path):
    work = tmp_path / "app_copy"
    shutil.copytree(TEMPLATE, work, ignore=shutil.ignore_patterns("__pycache__"))
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "DATABASE_PATH")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
        cwd=work, env=env, capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "4 passed" in result.stdout
    assert not (work / "data").exists()  # tests use a temporary database


def test_template_detected_as_python_fastapi_app():
    from factory.core.policy import Features
    from factory.sandbox.commands import resolve_asgi_app
    from factory.sandbox.profiles import LanguageRegistry

    profile = LanguageRegistry(CONFIG_DIR, Features()).detect(TEMPLATE)
    assert profile is not None and profile.id == "python"
    assert resolve_asgi_app(TEMPLATE) == "app.main:app"
