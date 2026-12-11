"""Deterministic mock provider used by every test and by offline demos.

Responses come from `fixtures/mock_llm/<agent>/*.yaml`: each file has a `match`
(substring) or `regex` tested against the last user message, and a `response`. Files are
tried in name order; the agent's `default.yaml` is its fallback, then the top-level
`fixtures/mock_llm/default.yaml`. The mock keeps every request it received in `received`.
"""

from __future__ import annotations

import asyncio
import random
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field, ValidationError

from factory.core.errors import ConfigError, ProviderFatal, ProviderTimeout, RateLimited
from factory.core.paths import safe_join
from factory.core.settings import Settings
from factory.llm.providers.base import BaseLLMProvider, Capabilities, ProviderRequest
from factory.llm.tokens import estimate, estimate_messages
from factory.schemas.common import StrictModel, TokenSource
from factory.schemas.llm import LLMResponse

Sleep = Callable[[float], Awaitable[None]]
FaultName = Literal["ok", "rate_limit", "timeout", "malformed", "fatal", "truncated"]


class Faults(StrictModel):
    script: list[FaultName] = []
    probabilities: dict[FaultName, float] = {}
    retry_after_s: float | None = None


class MockConfig(StrictModel):
    name: str = "mock"
    kind: Literal["mock"] = "mock"
    fixtures_dir: str = "fixtures/mock_llm"
    report_usage: bool = True
    latency_ms: int | tuple[int, int] = 0
    seed: int = 0
    faults: Faults = Faults()
    capabilities: Capabilities = Capabilities()
    rate_limit: dict[str, Any] = {}
    models: list[str] = Field(default_factory=list)


class Fixture(StrictModel):
    match: str | None = None
    regex: str | None = None
    response: str

    def matches(self, text: str) -> bool:
        if self.match is None and self.regex is None:
            return True
        if self.match is not None and self.match in text:
            return True
        return self.regex is not None and re.search(self.regex, text) is not None


def _load_fixture(path: Path) -> Fixture:
    try:
        return Fixture.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"invalid mock fixture {path.name}: {exc}") from exc


class MockProvider(BaseLLMProvider):
    kind = "mock"

    def __init__(self, config: MockConfig | None = None, *, base_dir: Path | None = None,
                 sleep: Sleep | None = None) -> None:
        self.config = config or MockConfig()
        self.name = self.config.name
        self.capabilities = self.config.capabilities
        self.requests_per_minute = self.config.rate_limit.get("requests_per_minute")
        root = Path(base_dir) if base_dir is not None else Path.cwd()
        fixtures = Path(self.config.fixtures_dir)
        self.fixtures_dir = fixtures if fixtures.is_absolute() else root / fixtures
        self._sleep = sleep or asyncio.sleep
        self.received: list[ProviderRequest] = []
        self.reset()

    @classmethod
    def from_config(cls, config: dict[str, Any], *, settings: Settings,
                    base_dir: Path) -> MockProvider:
        try:
            return cls(MockConfig.model_validate(config), base_dir=base_dir)
        except ValidationError as exc:
            raise ConfigError(f"invalid mock provider config: {exc}") from exc

    def reset(self) -> None:
        """Restart the seeded random source (and the fault script)."""
        self._rng = random.Random(self.config.seed)
        self.calls = 0

    # ---- fixtures ---------------------------------------------------------------

    def _candidates(self, agent: str | None) -> list[Path]:
        paths: list[Path] = []
        if agent:
            folder = safe_join(self.fixtures_dir, agent)
            if folder.is_dir():
                files = sorted(p for p in folder.glob("*.yaml") if p.name != "default.yaml")
                paths.extend(files)
                if (folder / "default.yaml").is_file():
                    paths.append(folder / "default.yaml")
        top = self.fixtures_dir / "default.yaml"
        if top.is_file():
            paths.append(top)
        return paths

    def response_text(self, req: ProviderRequest) -> str:
        last_user = next((m.content for m in reversed(req.messages) if m.role == "user"), "")
        for path in self._candidates(req.agent):
            fixture = _load_fixture(path)
            if fixture.matches(last_user):
                return fixture.response
        raise ProviderFatal(f"mock: no fixture matches for agent {req.agent!r}")

    # ---- call -------------------------------------------------------------------

    # ---- faults -----------------------------------------------------------------

    def next_fault(self) -> FaultName:
        """The scripted fault for this call; after the script, the seeded
        probabilities; otherwise `ok`. Same seed, same sequence."""
        index = self.calls - 1
        if index < len(self.config.faults.script):
            return self.config.faults.script[index]
        roll = self._rng.random()
        for fault, probability in sorted(self.config.faults.probabilities.items()):
            if roll < probability:
                return fault
            roll -= probability
        return "ok"

    def _latency_s(self) -> float:
        value = self.config.latency_ms
        ms = self._rng.randint(value[0], value[1]) if isinstance(value, tuple) else value
        return ms / 1000

    def _response(self, req: ProviderRequest, text: str, finish: str,
                  latency_ms: int) -> LLMResponse:
        if self.config.report_usage:
            tin = estimate_messages(req.messages)
            tout = estimate(text)
            counts: dict[str, Any] = {"input_tokens": tin, "output_tokens": tout,
                                      "total_tokens": tin + tout,
                                      "token_source": TokenSource.provider}
        else:
            counts = {"input_tokens": None, "output_tokens": None, "total_tokens": None,
                      "token_source": TokenSource.unknown}
        return LLMResponse(content=text, model=req.model, latency_ms=latency_ms,
                           finish_reason=finish, provider_meta={"provider": self.name},
                           **counts)

    async def complete(self, req: ProviderRequest) -> LLMResponse:
        self.received.append(req)
        self.calls += 1
        start = time.perf_counter()
        fault = self.next_fault()
        delay = self._latency_s()
        if delay:
            await self._sleep(delay)
        if fault == "rate_limit":
            raise RateLimited("mock: rate limited", retry_after_s=self.config.faults.retry_after_s)
        if fault == "timeout":
            raise ProviderTimeout("mock: timeout")
        if fault == "fatal":
            raise ProviderFatal("mock: fatal (invalid api key)")
        text = self.response_text(req)
        finish = "stop"
        if fault == "truncated":
            text, finish = text[: len(text) // 2], "length"
        elif fault == "malformed":
            text = "Sure, here it is:\n" + text[: len(text) // 2]
        latency_ms = int((time.perf_counter() - start) * 1000)
        return self._response(req, text, finish, latency_ms)
