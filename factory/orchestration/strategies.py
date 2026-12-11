"""Strategies: the same graph, configured three ways (used by M08's comparison runner).

- `sequential` (baseline): every agent runs (no skipping by route), tasks one at a time,
  cache off, no combined spec call.
- `adaptive`: route-based skipping, combined spec, cache on, tasks one at a time.
- `parallel`: adaptive plus the `Send` fan-out (the normal default).
"""

from __future__ import annotations

from dataclasses import dataclass

from factory.core.interfaces import LLMGateway
from factory.schemas.common import Strategy
from factory.schemas.llm import LLMRequest, LLMResponse


@dataclass(frozen=True)
class StrategyConfig:
    name: Strategy
    skip_by_route: bool
    combined_spec: bool
    cache: bool
    parallel: bool


CONFIGS = {
    Strategy.sequential: StrategyConfig(Strategy.sequential, skip_by_route=False,
                                        combined_spec=False, cache=False, parallel=False),
    Strategy.adaptive: StrategyConfig(Strategy.adaptive, skip_by_route=True,
                                      combined_spec=True, cache=True, parallel=False),
    Strategy.parallel: StrategyConfig(Strategy.parallel, skip_by_route=True,
                                      combined_spec=True, cache=True, parallel=True),
}


def config_for(strategy: Strategy | str) -> StrategyConfig:
    return CONFIGS[Strategy(strategy)]


class NoCacheGateway:
    """Sends every request with `cache_policy="never"` (the sequential baseline)."""

    def __init__(self, inner: LLMGateway) -> None:
        self.inner = inner

    @property
    def budget(self):
        return getattr(self.inner, "budget", None)

    async def call(self, request: LLMRequest) -> LLMResponse:
        return await self.inner.call(request.model_copy(update={"cache_policy": "never"}))


def gateway_for(gateway: LLMGateway, config: StrategyConfig) -> LLMGateway:
    return gateway if config.cache else NoCacheGateway(gateway)


def max_in_flight(config: StrategyConfig, cap: int) -> int:
    """Tasks dispatched at once: the policy cap with the fan-out, else one."""
    return max(1, cap) if config.parallel else 1


__all__ = ["CONFIGS", "NoCacheGateway", "StrategyConfig", "config_for", "gateway_for",
           "max_in_flight"]
