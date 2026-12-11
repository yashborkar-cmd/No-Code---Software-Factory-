"""Shared M07 helpers: workspaces on disk, fake secrets, a policy and a database."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from factory.core.policy import Policy, load_policy
from factory.core.settings import get_settings

ROOT = Path(__file__).resolve().parents[3]
FAKE_KEY = "sk-FAKEtestKey0123456789abcdefABCDEF"
OLD_KEY = "ghp_FAKE0123456789abcdefghijklmnopqrstuv"


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch, tmp_path):
    for name in ("LLM_API_KEY", "GITHUB_TOKEN", "SLACK_WEBHOOK_URL", "GITHUB_API_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FACTORY_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def policy() -> Policy:
    return load_policy(ROOT / "config" / "policy.yaml")


def write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                            check=True, env={**__import__("os").environ,
                                              "GIT_TERMINAL_PROMPT": "0"})
    return result.stdout.strip()
