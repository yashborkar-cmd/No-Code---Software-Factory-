"""Shared helpers for M04 tests. Every agent runs on the mock provider through the real
gateway; `SpyGateway` keeps each `LLMRequest` so tests can check prompts and versions."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from factory.core.interfaces import AgentContext
from factory.core.policy import Policy
from factory.llm.gateway import Gateway
from factory.llm.models import load_models
from factory.llm.providers.mock import Faults, MockConfig, MockProvider
from factory.schemas.llm import LLMRequest, LLMResponse
from factory.schemas.project import ProjectProfile

REPO = Path(__file__).resolve().parents[3]
MOCK_DIR = REPO / "fixtures" / "mock_llm"


def _deep_update(base: dict, changes: dict) -> dict:
    out = dict(base)
    for key, value in changes.items():
        out[key] = (_deep_update(out[key], value)
                    if isinstance(value, dict) and isinstance(out.get(key), dict) else value)
    return out


def make_policy(**changes) -> Policy:
    data = yaml.safe_load((REPO / "config" / "policy.yaml").read_text(encoding="utf-8"))
    return Policy.model_validate(_deep_update(data, changes))


class SpyGateway:
    """Wraps the real gateway and records every request and response."""

    def __init__(self, inner: Gateway, provider: MockProvider) -> None:
        self.inner = inner
        self.provider = provider
        self.requests: list[LLMRequest] = []
        self.responses: list[LLMResponse] = []

    async def call(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        response = await self.inner.call(request)
        self.responses.append(response)
        return response

    @property
    def calls(self) -> int:
        return len(self.requests)

    def prompt(self, index: int = -1) -> str:
        return "\n".join(m.content for m in self.requests[index].messages)


def write_fixture(root: Path, agent: str, name: str, response: str,
                  match: str | None = None, regex: str | None = None) -> Path:
    folder = root / agent
    folder.mkdir(parents=True, exist_ok=True)
    data: dict = {"response": response}
    if match is not None:
        data["match"] = match
    if regex is not None:
        data["regex"] = regex
    path = folder / f"{name}.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def make_ctx(*, fixtures_dir: Path | None = None, script=(),
             profile: ProjectProfile | None = None, ticket_key: str | None = "LM-6",
             policy: Policy | None = None) -> tuple[AgentContext, SpyGateway]:
    policy = policy or make_policy()
    config = MockConfig(fixtures_dir=str(fixtures_dir or MOCK_DIR),
                        faults=Faults(script=list(script)))
    provider = MockProvider(config, base_dir=REPO)
    models = load_models(REPO / "config" / "models.yaml")
    gateway = Gateway(provider, policy=policy, models=models)
    spy = SpyGateway(gateway, provider)
    ctx = AgentContext(gateway=spy, run_id="run-1", ticket_key=ticket_key, policy=policy,
                       profile=profile)
    return ctx, spy


def make_profile(**changes) -> ProjectProfile:
    data = {
        "project_id": "p1", "fingerprint": "abc123", "language": "python",
        "framework": "fastapi", "package_manager": "pip", "install_command": None,
        "build_command": None, "test_command": "python -m pytest", "start_command": None,
        "entry_points": ["app/main.py"], "file_count": 12,
        "outline": "python fastapi app; routes GET /leaves", "symbol_index_path": "",
        "database": None, "baseline": None, "mode": "full",
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
    }
    data.update(changes)
    return ProjectProfile.model_validate(data)


@pytest.fixture
def mock_dir(tmp_path: Path) -> Path:
    path = tmp_path / "mock_llm"
    path.mkdir()
    (path / "default.yaml").write_text("response: OK\n", encoding="utf-8")
    return path


class ScriptedGateway:
    """Returns canned (content, finish_reason) answers in order; records requests."""

    def __init__(self, *answers: tuple[str, str] | str, delay_s: float = 0) -> None:
        self.answers = [a if isinstance(a, tuple) else (a, "stop") for a in answers]
        self.requests: list[LLMRequest] = []
        self.delay_s = delay_s

    async def call(self, request: LLMRequest) -> LLMResponse:
        import asyncio

        self.requests.append(request)
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        content, finish = self.answers[min(len(self.requests), len(self.answers)) - 1]
        return LLMResponse(content=content, input_tokens=None, output_tokens=None,
                           total_tokens=None, token_source="unknown", model="scripted",
                           latency_ms=0, finish_reason=finish, provider_meta={})

    @property
    def calls(self) -> int:
        return len(self.requests)


def scripted_ctx(gateway: ScriptedGateway, policy: Policy | None = None,
                 profile: ProjectProfile | None = None) -> AgentContext:
    return AgentContext(gateway=gateway, run_id="run-1", ticket_key="LM-6",
                        policy=policy or make_policy(), profile=profile)
