"""Shared fixtures for M01 tests. Everything runs on the mock provider or a local stub."""

from pathlib import Path

import pytest

from factory.schemas.llm import Message

REPO = Path(__file__).resolve().parents[3]


def user(text: str) -> list[Message]:
    return [Message(role="user", content=text)]


@pytest.fixture
def repo_root() -> Path:
    return REPO


@pytest.fixture
def fixtures_dir(tmp_path: Path) -> Path:
    """An empty mock fixtures folder."""
    path = tmp_path / "mock_llm"
    path.mkdir()
    return path
