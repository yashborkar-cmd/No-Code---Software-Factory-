"""LLM usage records. Unknown tokens and cost are NULL, never 0."""

from __future__ import annotations

import sqlite3
from typing import Any

from factory.schemas.llm import UsageRecord
from factory.storage.db import dt_to_str, str_to_dt, transaction
from factory.storage.repos.base import Repo

_COLUMNS = ("id", "run_id", "ticket_key", "agent", "model", "attempt", "input_tokens",
            "output_tokens", "token_source", "cost_usd", "cost_source", "latency_ms",
            "cache_hit", "status", "error_type", "created_at", "redactions")


def _usage(row: sqlite3.Row) -> UsageRecord:
    data = {name: row[name] for name in _COLUMNS}
    data["cache_hit"] = bool(row["cache_hit"])
    data["created_at"] = str_to_dt(row["created_at"])
    return UsageRecord(**data)


def _sum_known(values: list[Any]) -> Any:
    """Sum when every value is known; None when any is unknown or there are none."""
    if not values or any(v is None for v in values):
        return None
    return sum(values)


class UsageRepo(Repo):
    def record(self, usage: UsageRecord) -> UsageRecord:
        values = usage.model_dump(include=set(_COLUMNS))
        values["agent"] = usage.agent.value
        values["token_source"] = usage.token_source.value
        values["cost_source"] = usage.cost_source.value
        values["cache_hit"] = int(usage.cache_hit)
        values["created_at"] = dt_to_str(usage.created_at)
        with transaction(self.conn):
            self.conn.execute(
                f"INSERT INTO usage_records ({', '.join(_COLUMNS)}) "
                f"VALUES ({', '.join('?' for _ in _COLUMNS)})",
                [values[c] for c in _COLUMNS])
        return usage

    def for_run(self, run_id: str) -> list[UsageRecord]:
        rows = self.conn.execute(
            "SELECT * FROM usage_records WHERE run_id = ? ORDER BY created_at, rowid",
            (run_id,)).fetchall()
        return [_usage(r) for r in rows]

    def for_ticket(self, ticket_key: str) -> list[UsageRecord]:
        rows = self.conn.execute(
            "SELECT * FROM usage_records WHERE ticket_key = ? ORDER BY created_at, rowid",
            (ticket_key,)).fetchall()
        return [_usage(r) for r in rows]

    @staticmethod
    def totals(records: list[UsageRecord]) -> dict[str, Any]:
        """Honest totals: a sum is None when any part of it is unknown.

        Cache hits add no tokens and no cost, so they are left out of the sums.
        """
        billable = [r for r in records if not r.cache_hit]
        return {
            "calls": len(records),
            "cache_hits": len(records) - len(billable),
            "errors": sum(1 for r in records if r.status == "error"),
            "input_tokens": _sum_known([r.input_tokens for r in billable]) if billable else 0,
            "output_tokens": _sum_known([r.output_tokens for r in billable]) if billable else 0,
            "cost_usd": _sum_known([r.cost_usd for r in billable]) if billable else None,
            "unknown_cost_calls": sum(1 for r in billable if r.cost_usd is None),
            "token_sources": sorted({r.token_source.value for r in billable}),
        }
