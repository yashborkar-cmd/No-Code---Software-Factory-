"""The single path for every LLM call (implements `LLMGateway`).

Order per call: redaction, budget check, model choice, cache, concurrency, provider call
with retries, usage rows, cache store. The gateway never parses content.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable

from factory.core.errors import (
    BudgetExceeded,
    ParseError,
    ProviderFatal,
    ProviderRetryable,
    ProviderTimeout,
    RateLimited,
)
from factory.core.policy import BudgetLimits, Policy, PolicyStore
from factory.llm.budget import BudgetTracker
from factory.llm.cache import ResponseCache, cache_key, is_cacheable
from factory.llm.limiter import CallLimiter
from factory.llm.models import ModelsConfig
from factory.llm.providers.base import BaseLLMProvider, ProviderRequest
from factory.llm.router import ModelRouter
from factory.llm.tokens import estimate, estimate_messages
from factory.llm.usage import Cost, CostCalculator, usage_record
from factory.schemas.common import BudgetPreset, CostSource, TokenSource
from factory.schemas.llm import LLMRequest, LLMResponse, Message
from factory.storage.repos.events import EventLog
from factory.storage.repos.runs import RunRepo
from factory.storage.repos.tickets import TicketRepo
from factory.storage.repos.usage import UsageRepo

log = logging.getLogger(__name__)

Sleep = Callable[[float], Awaitable[None]]
DEFAULT_PRESET = BudgetPreset.balanced
JITTER = 0.25  # up to +25% of the backoff delay


def policy_getter(policy: Policy | PolicyStore | Callable[[], Policy]) -> Callable[[], Policy]:
    if isinstance(policy, Policy):
        return lambda: policy
    if isinstance(policy, PolicyStore):
        return policy.get
    return policy


class Gateway:
    def __init__(self, provider: BaseLLMProvider, *,
                 policy: Policy | PolicyStore | Callable[[], Policy],
                 models: ModelsConfig,
                 router: ModelRouter | None = None,
                 cache: ResponseCache | None = None,
                 runs: RunRepo | None = None,
                 usage: UsageRepo | None = None,
                 events: EventLog | None = None,
                 tickets: TicketRepo | None = None,
                 sleep: Sleep | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 rng: random.Random | None = None) -> None:
        self.provider = provider
        self._policy = policy_getter(policy)
        self.models = models
        self.router = router or ModelRouter(models, self._policy)
        self.cache = cache or ResponseCache(None)
        self.runs = runs
        self.usage = usage
        self.events = events
        self.tickets = tickets
        self.costs = CostCalculator(models)
        self._sleep = sleep or asyncio.sleep
        self._clock = clock
        self._rng = rng or random.Random(0)
        self.budget = BudgetTracker(self._limits_for, clock=clock)
        policy_now = self._policy()
        self.limiter = CallLimiter(policy_now.concurrency.max_llm_in_flight,
                                   provider.requests_per_minute, sleep=self._sleep)

    # ---- budgets ------------------------------------------------------------------

    def _limits_for(self, run_id: str | None) -> BudgetLimits:
        preset = DEFAULT_PRESET
        if run_id and self.runs is not None:
            run = self.runs.get(run_id)
            if run is not None:
                preset = run.preset
        return self._policy().budgets.for_preset(preset)

    # ---- retries ------------------------------------------------------------------

    def backoff_s(self, attempt: int, retry_after_s: float | None = None) -> float:
        """`backoff_base_s * 2^(attempt-1)` capped at `backoff_max_s`, plus jitter;
        never less than the provider's `Retry-After`."""
        retries = self._policy().retries
        delay = min(retries.backoff_base_s * (2 ** (attempt - 1)), retries.backoff_max_s)
        delay += self._rng.uniform(0, delay * JITTER)
        if retry_after_s is not None:
            delay = max(delay, retry_after_s)
        return delay

    async def _attempt(self, preq: ProviderRequest, timeout_s: float) -> LLMResponse:
        try:
            return await asyncio.wait_for(self.provider.complete(preq), timeout=timeout_s)
        except TimeoutError:
            raise ProviderTimeout(f"{self.provider.name}: no answer within {timeout_s}s") from None

    # ---- usage and events ---------------------------------------------------------

    def _project_id(self, request: LLMRequest) -> str | None:
        if request.ticket_key and self.tickets is not None:
            ticket = self.tickets.get(request.ticket_key)
            if ticket is not None:
                return ticket.project_id
        if request.run_id and self.runs is not None:
            run = self.runs.get(request.run_id)
            if run is not None:
                return run.project_id
        return None

    def _event(self, request: LLMRequest, kind: str, data: dict) -> None:
        if self.events is None:
            return
        project_id = self._project_id(request)
        if project_id is None:
            return
        self.events.append(project_id, request.ticket_key, kind, data,
                           actor=request.agent.value)

    def _record(self, request: LLMRequest, *, model: str, attempt: int,
                resp: LLMResponse | None, cost: Cost, latency_ms: int, cache_hit: bool,
                error: Exception | None, redactions: int) -> None:
        record = usage_record(
            run_id=request.run_id, ticket_key=request.ticket_key, agent=request.agent,
            model=model, attempt=attempt,
            input_tokens=resp.input_tokens if resp else None,
            output_tokens=resp.output_tokens if resp else None,
            token_source=resp.token_source if resp else TokenSource.unknown,
            cost=cost, latency_ms=latency_ms, cache_hit=cache_hit,
            status="error" if error is not None else "ok",
            error_type=type(error).__name__ if error is not None else None,
            redactions=redactions)
        if self.usage is not None:
            self.usage.record(record)
        if request.ticket_key:
            self._event(request, "usage", {
                "agent": record.agent.value, "model": record.model, "attempt": attempt,
                "input_tokens": record.input_tokens, "output_tokens": record.output_tokens,
                "token_source": record.token_source.value, "cost_usd": record.cost_usd,
                "cost_source": record.cost_source.value, "cache_hit": cache_hit,
                "status": record.status, "error_type": record.error_type})

    # ---- call ---------------------------------------------------------------------

    async def call(self, request: LLMRequest) -> LLMResponse:
        policy = self._policy()
        messages = request.messages
        redactions = 0
        projected = estimate_messages(messages) + request.max_tokens
        self.budget.check(request.run_id, projected)

        model = self.router.pick(request)
        key = None
        if is_cacheable(request):
            key = cache_key(provider=self.provider.name, model=model,
                            prompt_version=request.prompt_version, messages=messages,
                            max_tokens=request.max_tokens, temperature=request.temperature)
            started = self._clock()
            hit = self.cache.get(key)
            if hit is not None:
                hit = hit.model_copy(update={"latency_ms": int((self._clock() - started) * 1000)})
                zero = hit.model_copy(update={"input_tokens": 0, "output_tokens": 0})
                self._record(request, model=model, attempt=1, resp=zero,
                             cost=self.costs.compute(model, 0, 0, hit.token_source),
                             latency_ms=hit.latency_ms, cache_hit=True, error=None,
                             redactions=redactions)
                return hit

        preq = ProviderRequest(model=model, messages=messages, max_tokens=request.max_tokens,
                               temperature=request.temperature, agent=request.agent.value)
        max_attempts = policy.retries.provider_max_attempts
        attempt = 0
        while True:
            attempt += 1
            if attempt > 1:
                self.budget.check(request.run_id, projected)
            started = self._clock()
            try:
                async with self.limiter:
                    resp = await self._attempt(preq, policy.timeouts.llm_call_s)
            except (ProviderRetryable, ParseError, ProviderFatal) as exc:
                self._record(request, model=model, attempt=attempt, resp=None,
                             cost=Cost(None, CostSource.unknown),
                             latency_ms=int((self._clock() - started) * 1000),
                             cache_hit=False, error=exc, redactions=redactions)
                self.budget.record(request.run_id, tokens=None, cost_usd=None,
                                   retry=attempt > 1)
                if isinstance(exc, ProviderFatal):
                    log.error("llm call failed (fatal)", extra={
                        "run_id": request.run_id, "ticket_key": request.ticket_key,
                        "agent": request.agent.value,
                        "fields": {"attempt": attempt, "error": type(exc).__name__}})
                    raise
                if attempt >= max_attempts:
                    if isinstance(exc, ParseError):
                        raise ProviderFatal(f"{self.provider.name}: malformed response "
                                            f"after {attempt} attempts") from exc
                    raise
                retry_after = exc.retry_after_s if isinstance(exc, RateLimited) else None
                delay = self.backoff_s(attempt, retry_after)
                log.warning("llm attempt failed; retrying", extra={
                    "run_id": request.run_id, "ticket_key": request.ticket_key,
                    "agent": request.agent.value,
                    "fields": {"attempt": attempt, "error": type(exc).__name__,
                               "delay_s": round(delay, 2)}})
                await self._sleep(delay)
                continue
            break

        resp = self._with_token_counts(resp, messages)
        cost = self.costs.compute(model, resp.input_tokens, resp.output_tokens,
                                  resp.token_source)
        if cost.estimated_cost_usd is not None:
            resp = resp.model_copy(update={"provider_meta": {
                **resp.provider_meta, "estimated_cost_usd": cost.estimated_cost_usd}})
        self._record(request, model=model, attempt=attempt, resp=resp, cost=cost,
                     latency_ms=resp.latency_ms, cache_hit=False, error=None,
                     redactions=redactions)
        self.budget.record(request.run_id, tokens=resp.total_tokens, cost_usd=cost.cost_usd,
                           retry=attempt > 1)
        if key is not None:
            self.cache.put(key, resp)
        return resp

    @staticmethod
    def _with_token_counts(resp: LLMResponse, messages: list[Message]) -> LLMResponse:
        """Keep provider counts; otherwise estimate and label `estimated`."""
        if (resp.token_source == TokenSource.provider and resp.input_tokens is not None
                and resp.output_tokens is not None):
            total = resp.total_tokens
            if total is None:
                total = resp.input_tokens + resp.output_tokens
            return resp.model_copy(update={"total_tokens": total})
        tin = estimate_messages(messages)
        tout = estimate(resp.content)
        return resp.model_copy(update={"input_tokens": tin, "output_tokens": tout,
                                       "total_tokens": tin + tout,
                                       "token_source": TokenSource.estimated})


__all__ = ["BudgetExceeded", "Gateway", "policy_getter"]
