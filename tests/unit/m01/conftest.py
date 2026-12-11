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


def _deep_update(base: dict, changes: dict) -> dict:
    out = dict(base)
    for k, v in changes.items():
        out[k] = _deep_update(out[k], v) if isinstance(v, dict) and isinstance(
            out.get(k), dict) else v
    return out


def make_policy(**changes):
    """The repository policy with nested overrides, e.g. make_policy(retries={...})."""
    import yaml

    from factory.core.policy import Policy

    data = yaml.safe_load((REPO / "config" / "policy.yaml").read_text(encoding="utf-8"))
    return Policy.model_validate(_deep_update(data, changes))


def make_request(text: str = "hello", **changes):
    from factory.schemas.llm import LLMRequest

    data = {"agent": "developer", "messages": user(text), "max_tokens": 100,
            "prompt_version": "v1", "run_id": "run-1", "ticket_key": None}
    data.update(changes)
    return LLMRequest(**data)


class FakeTime:
    """Injected clock and sleep: backoff tests run instantly."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
def db(tmp_path: Path):
    from factory.storage.migrate import open_database

    conn = open_database(tmp_path / "data" / "factory.db")
    yield conn
    conn.close()


@pytest.fixture
def models():
    from factory.llm.models import load_models

    return load_models(REPO / "config" / "models.yaml")


@pytest.fixture
def make_mock():
    """make_mock(script=[...], **config) -> MockProvider on the repository fixtures."""
    from factory.llm.providers.mock import Faults, MockConfig, MockProvider

    def build(script=(), probabilities=None, retry_after_s=None, **config):
        faults = Faults(script=list(script), probabilities=probabilities or {},
                        retry_after_s=retry_after_s)
        return MockProvider(MockConfig(faults=faults, **config), base_dir=REPO)

    return build
