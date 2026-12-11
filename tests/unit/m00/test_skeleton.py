"""AC-M00-01: the package installs and the test setup is configured."""

import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def test_ac_m00_01_python_version() -> None:
    assert sys.version_info >= (3, 11)


def test_ac_m00_01_package_imports() -> None:
    import factory
    import factory.core
    import factory.schemas
    import factory.storage

    assert factory.__version__


def test_ac_m00_01_pytest_markers_declared() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    markers = " ".join(config["tool"]["pytest"]["ini_options"]["markers"])
    assert "docker:" in markers
    assert "network:" in markers


@pytest.mark.parametrize("name", [".env", "/data/", "workspaces/", "recordings/", "__pycache__/"])
def test_ac_m00_01_gitignore(name: str) -> None:
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert name in lines


def test_ac_m00_01_gitignore_data_rule_is_root_only() -> None:
    """An unanchored `data/` also hides nested test and fixture folders (`Data/` on Windows)."""
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/" not in lines


def test_ac_m00_01_env_example_has_no_secret_values() -> None:
    env = {}
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            env[key] = value
    for key in ("LLM_PROVIDER", "LLM_API_KEY", "GITHUB_TOKEN", "FACTORY_DATA_DIR",
                "FACTORY_WORKSPACES_DIR", "FACTORY_ALLOWED_ROOTS", "AUTH_MODE",
                "SLACK_WEBHOOK_URL", "DATABASE_URL_READONLY"):
        assert key in env
    assert env["LLM_API_KEY"] == ""
    assert env["GITHUB_TOKEN"] == ""
