"""Model choice by tier (`config/models.yaml`).

`features.model_routing` off: always the default model (the cheap tier).
On: cheap by default; strong for the architect, for a developer call whose ticket has
already been attempted (`attempts >= 1`, i.e. a fix), and when the caller asks for the
strong tier explicitly.
"""

from __future__ import annotations

from collections.abc import Callable

from factory.core.policy import Policy
from factory.llm.models import ModelsConfig
from factory.schemas.common import AgentName
from factory.schemas.llm import LLMRequest


class ModelRouter:
    def __init__(self, models: ModelsConfig, policy: Callable[[], Policy],
                 ticket_attempts: Callable[[str], int] | None = None) -> None:
        self.models = models
        self._policy = policy
        self._ticket_attempts = ticket_attempts

    def tier(self, request: LLMRequest) -> str:
        if not self._policy().features.model_routing:
            return "default"
        if request.agent == AgentName.architect or request.model_tier == "strong":
            return "strong"
        if (request.agent == AgentName.developer and request.ticket_key
                and self._ticket_attempts is not None
                and self._ticket_attempts(request.ticket_key) >= 1):
            return "strong"
        return "cheap"

    def pick(self, request: LLMRequest) -> str:
        tier = self.tier(request)
        if tier == "default":
            return self.models.default_model
        return self.models.tier_model(tier)
