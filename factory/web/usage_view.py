"""Honest usage figures for display. Unknown stays unknown; estimates are labelled."""

from __future__ import annotations

from dataclasses import dataclass, field

from factory.schemas.llm import UsageRecord
from factory.storage.repos import UsageRepo


@dataclass
class UsageSummary:
    calls: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    errors: int = 0
    retries: int = 0
    tokens_in: int | None = 0
    tokens_out: int | None = 0
    sources: list[str] = field(default_factory=list)
    cost: float | None = None
    unknown_cost_calls: int = 0
    avg_latency_ms: float | None = None
    tokens_known: int = 0
    unknown_token_calls: int = 0
    in_known: int = 0
    out_known: int = 0

    @property
    def tokens_total(self) -> int | None:
        if self.tokens_in is None or self.tokens_out is None:
            return None
        return self.tokens_in + self.tokens_out

    @property
    def tokens_display(self) -> str:
        """Exact when every call is known, "N+" when some are not, else "unknown"."""
        if self.tokens_total is not None:
            return f"{self.tokens_total:,}"
        if self.tokens_known:
            return f"{self.tokens_known:,}+"
        return "unknown"

    @property
    def in_display(self) -> str:
        return _display(self.tokens_in, self.in_known)

    @property
    def out_display(self) -> str:
        return _display(self.tokens_out, self.out_known)

    @property
    def incomplete(self) -> bool:
        return self.tokens_total is None and self.tokens_known > 0

    @property
    def estimated(self) -> bool:
        return "estimated" in self.sources

    @property
    def source_label(self) -> str:
        """The single honest label for a token figure."""
        if not self.sources or self.tokens_total is None:
            return "unknown"
        return "estimated" if self.estimated else "provider"


def _display(exact: int | None, known: int) -> str:
    if exact is not None:
        return f"{exact:,}"
    return f"{known:,}+" if known else "unknown"


def summarize(records: list[UsageRecord]) -> UsageSummary:
    totals = UsageRepo.totals(records)
    live = [r for r in records if not r.cache_hit]
    latencies = [r.latency_ms for r in live]
    known = [(r.input_tokens or 0) + (r.output_tokens or 0) for r in live
             if r.input_tokens is not None and r.output_tokens is not None]
    return UsageSummary(
        calls=totals["calls"], cache_hits=totals["cache_hits"],
        cache_misses=totals["calls"] - totals["cache_hits"], errors=totals["errors"],
        retries=sum(1 for r in records if r.attempt > 1),
        tokens_in=totals["input_tokens"], tokens_out=totals["output_tokens"],
        sources=totals["token_sources"], cost=totals["cost_usd"],
        unknown_cost_calls=totals["unknown_cost_calls"],
        avg_latency_ms=(sum(latencies) / len(latencies)) if latencies else None,
        tokens_known=sum(known), unknown_token_calls=len(live) - len(known),
        in_known=sum(r.input_tokens or 0 for r in live),
        out_known=sum(r.output_tokens or 0 for r in live))
