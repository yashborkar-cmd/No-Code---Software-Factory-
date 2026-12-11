"""LLM request, response and usage contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime

from factory.schemas.common import AgentName, CostSource, StrictModel, TokenSource


class Message(StrictModel):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMRequest(StrictModel):
    agent: AgentName
    messages: list[Message]
    max_tokens: int
    temperature: float = 0
    model_tier: Literal["cheap", "strong"] = "cheap"
    cache_policy: Literal["never", "deterministic"] = "deterministic"
    prompt_version: str
    run_id: str | None
    ticket_key: str | None


class LLMResponse(StrictModel):
    content: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    token_source: TokenSource
    model: str
    latency_ms: int
    finish_reason: str | None
    provider_meta: dict
    cached: bool = False


class UsageRecord(StrictModel):
    id: str
    run_id: str | None
    ticket_key: str | None
    agent: AgentName
    model: str
    attempt: int
    input_tokens: int | None
    output_tokens: int | None
    token_source: TokenSource
    cost_usd: float | None
    cost_source: CostSource
    latency_ms: int
    cache_hit: bool
    status: Literal["ok", "error"]
    error_type: str | None
    created_at: AwareDatetime
    redactions: int = 0
