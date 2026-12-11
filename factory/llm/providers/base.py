"""Provider base class. A provider turns one `ProviderRequest` into one `LLMResponse`
or raises a typed provider error. Retries, budgets and caching live in the gateway."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field

from factory.core.settings import Settings
from factory.schemas.common import StrictModel
from factory.schemas.llm import LLMResponse, Message


class Capabilities(StrictModel):
    """What the provider supports. Informational only: nothing relies on json_mode or
    streaming; `system_role=False` makes the HTTP provider fold the system message."""

    system_role: bool = True
    json_mode: bool = False
    max_context: int | None = Field(default=None, gt=0)
    streaming: bool = False


class ProviderRequest(StrictModel):
    model: str
    messages: list[Message]
    max_tokens: int = Field(gt=0)
    temperature: float = 0
    agent: str | None = None  # informational; the mock uses it to pick fixtures


class BaseLLMProvider(ABC):
    name: str
    capabilities: Capabilities
    requests_per_minute: int | None = None

    kind: ClassVar[str] = ""

    @classmethod
    @abstractmethod
    def from_config(cls, config: dict[str, Any], *, settings: Settings,
                    base_dir: Path) -> BaseLLMProvider:
        """Build from a parsed `config/providers/<name>.yaml`. Relative paths in the
        config resolve against `base_dir` (the folder holding `config/`)."""

    @abstractmethod
    async def complete(self, req: ProviderRequest) -> LLMResponse:
        """One call. Raises RateLimited, ProviderTimeout, ProviderRetryable or
        ProviderFatal; never retries by itself."""

    async def aclose(self) -> None:  # noqa: B027 - optional hook
        """Release network resources (HTTP clients)."""
