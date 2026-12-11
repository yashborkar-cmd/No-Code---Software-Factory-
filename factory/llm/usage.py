"""Cost calculation and usage records. Never invents measurements:
unknown cost is `None` with `cost_source=unknown`, never 0."""

from __future__ import annotations

from dataclasses import dataclass

from factory.core.ids import new_id
from factory.llm.models import ModelsConfig
from factory.schemas.common import AgentName, CostSource, TokenSource, utcnow
from factory.schemas.llm import UsageRecord

PER_MTOK = 1_000_000


@dataclass(frozen=True)
class Cost:
    cost_usd: float | None
    cost_source: CostSource
    estimated_cost_usd: float | None = None  # only for estimated tokens; never shown as actual


class CostCalculator:
    """`cost = in * price_in + out * price_out` (prices per 1M tokens from models.yaml).

    Only when both prices are set and the token counts come from the provider.
    Estimated tokens give `cost_usd=None` plus a separate `estimated_cost_usd`.
    """

    def __init__(self, models: ModelsConfig) -> None:
        self.models = models

    def compute(self, model: str, input_tokens: int | None, output_tokens: int | None,
                token_source: TokenSource) -> Cost:
        info = self.models.info(model)
        if (info is None or info.price_in_per_mtok is None or info.price_out_per_mtok is None
                or input_tokens is None or output_tokens is None):
            return Cost(None, CostSource.unknown)
        value = (input_tokens * info.price_in_per_mtok
                 + output_tokens * info.price_out_per_mtok) / PER_MTOK
        if token_source == TokenSource.provider:
            return Cost(value, CostSource.configured_price)
        if token_source == TokenSource.estimated:
            return Cost(None, CostSource.unknown, estimated_cost_usd=value)
        return Cost(None, CostSource.unknown)


def usage_record(*, run_id: str | None, ticket_key: str | None, agent: AgentName, model: str,
                 attempt: int, input_tokens: int | None, output_tokens: int | None,
                 token_source: TokenSource, cost: Cost, latency_ms: int, cache_hit: bool,
                 status: str, error_type: str | None, redactions: int) -> UsageRecord:
    return UsageRecord(id=new_id(), run_id=run_id, ticket_key=ticket_key, agent=agent,
                       model=model, attempt=attempt, input_tokens=input_tokens,
                       output_tokens=output_tokens, token_source=token_source,
                       cost_usd=cost.cost_usd, cost_source=cost.cost_source,
                       latency_ms=latency_ms, cache_hit=cache_hit, status=status,
                       error_type=error_type, created_at=utcnow(), redactions=redactions)
