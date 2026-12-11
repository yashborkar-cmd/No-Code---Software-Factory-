"""Per-run budgets: tokens, known cost, wall time, call count (retries are tracked).
Checked before every provider call; over budget raises `BudgetExceeded` before any
network call."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from factory.core.errors import BudgetExceeded
from factory.core.policy import BudgetLimits

NO_RUN = ""  # budget bucket for calls without a run id (probe, ad-hoc tools)


@dataclass
class RunBudget:
    limits: BudgetLimits
    started_at: float
    tokens: int = 0
    cost_usd: float = 0.0
    unknown_cost_calls: int = 0
    calls: int = 0
    retries: int = 0


class BudgetTracker:
    """`limits_for(run_id)` gives a run's limits (from its preset) the first time it is
    seen; the run's wall clock starts then, unless `start()` was called earlier."""

    def __init__(self, limits_for: Callable[[str | None], BudgetLimits],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._limits_for = limits_for
        self._clock = clock
        self._runs: dict[str, RunBudget] = {}
        self._lock = threading.RLock()

    def start(self, run_id: str | None, limits: BudgetLimits | None = None, *,
              elapsed_s: float = 0.0, tokens: int = 0, cost_usd: float = 0.0,
              calls: int = 0, retries: int = 0) -> RunBudget:
        """Register a run (optionally with usage already spent, e.g. after a restart)."""
        with self._lock:
            budget = RunBudget(limits=limits or self._limits_for(run_id),
                               started_at=self._clock() - elapsed_s, tokens=tokens,
                               cost_usd=cost_usd, calls=calls, retries=retries)
            self._runs[run_id or NO_RUN] = budget
            return budget

    def _get(self, run_id: str | None) -> RunBudget:
        budget = self._runs.get(run_id or NO_RUN)
        return budget if budget is not None else self.start(run_id)

    def known(self, run_id: str | None) -> bool:
        return (run_id or NO_RUN) in self._runs

    def check(self, run_id: str | None, projected_tokens: int) -> None:
        """Raise BudgetExceeded if one more call of `projected_tokens` would break a limit."""
        b = self._get(run_id)
        elapsed = self._clock() - b.started_at
        if elapsed > b.limits.max_seconds:
            raise BudgetExceeded("time", round(elapsed, 1), b.limits.max_seconds)
        if b.calls + 1 > b.limits.max_calls:
            raise BudgetExceeded("calls", b.calls + 1, b.limits.max_calls)
        if b.tokens + projected_tokens > b.limits.max_tokens:
            raise BudgetExceeded("tokens", b.tokens + projected_tokens, b.limits.max_tokens)
        if b.limits.max_cost_usd is not None and b.cost_usd >= b.limits.max_cost_usd:
            raise BudgetExceeded("cost", round(b.cost_usd, 6), b.limits.max_cost_usd)

    def record(self, run_id: str | None, *, tokens: int | None, cost_usd: float | None,
               retry: bool = False) -> None:
        """Count one provider attempt. Unknown cost is counted, not added as 0."""
        with self._lock:
            b = self._get(run_id)
            b.calls += 1
            b.tokens += tokens or 0
            if cost_usd is None:
                b.unknown_cost_calls += 1
            else:
                b.cost_usd += cost_usd
            if retry:
                b.retries += 1

    def snapshot(self, run_id: str | None) -> dict[str, Any]:
        b = self._get(run_id)
        known_cost = b.cost_usd if b.unknown_cost_calls == 0 else None
        return {
            "tokens": b.tokens, "max_tokens": b.limits.max_tokens,
            "cost_usd": known_cost, "cost_usd_known_part": b.cost_usd,
            "unknown_cost_calls": b.unknown_cost_calls, "max_cost_usd": b.limits.max_cost_usd,
            "elapsed_s": round(self._clock() - b.started_at, 3),
            "max_seconds": b.limits.max_seconds,
            "calls": b.calls, "max_calls": b.limits.max_calls, "retries": b.retries,
        }
