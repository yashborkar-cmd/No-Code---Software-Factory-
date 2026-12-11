"""Model choice by tier. With `features.model_routing` off: always the default model."""

from __future__ import annotations

from collections.abc import Callable

from factory.core.policy import Policy
from factory.llm.models import ModelsConfig
from factory.schemas.llm import LLMRequest


class ModelRouter:
    def __init__(self, models: ModelsConfig, policy: Callable[[], Policy],
                 ticket_attempts: Callable[[str], int] | None = None) -> None:
        self.models = models
        self._policy = policy
        self._ticket_attempts = ticket_attempts

    def pick(self, request: LLMRequest) -> str:
        return self.models.default_model
