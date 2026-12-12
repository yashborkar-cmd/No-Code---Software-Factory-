"""T08-03: the factory image definition (static checks; the build itself is run in the
rehearsal and by `docker compose build`)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = (ROOT / "docker" / "factory.Dockerfile").read_text(encoding="utf-8")


def test_image_is_python_312_slim_with_git():
    assert DOCKERFILE.startswith("#") and "FROM python:3.12-slim" in DOCKERFILE
    assert "git" in DOCKERFILE.split("pip install")[0]


def test_services_run_as_a_non_root_user_by_default():
    final_base = DOCKERFILE.split("AS dev")[0]
    assert "useradd" in final_base and "\nUSER factory" in final_base


def test_package_is_installed_and_runtime_dirs_exist():
    assert "RUN pip install ." in DOCKERFILE
    for path in ("/data", "/workspaces"):
        assert path in DOCKERFILE


def test_no_secret_or_provider_detail_is_baked_in():
    lowered = DOCKERFILE.lower()
    assert "api_key" not in lowered and "openai" not in lowered and "anthropic" not in lowered
    assert "COPY .env" not in DOCKERFILE


def test_dockerignore_keeps_secrets_and_runtime_data_out_of_the_build_context():
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for entry in (".env", ".git", "data", "workspaces"):
        assert entry in ignored
