"""LLM gateway and providers (M01). Every LLM call goes through `Gateway`;
`build_gateway()` wires it from settings, policy, config files and the database."""

from __future__ import annotations

import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from factory.core.errors import ConfigError
from factory.core.policy import Policy, PolicyStore
from factory.core.settings import Settings, get_settings
from factory.llm.cache import ResponseCache
from factory.llm.gateway import Gateway
from factory.llm.models import load_models
from factory.llm.providers.base import BaseLLMProvider
from factory.llm.providers.recording import RecordingProvider, ReplayProvider
from factory.llm.providers.registry import load_provider
from factory.llm.router import ModelRouter
from factory.storage.repos import CacheRepo, EventLog, RunRepo, TicketRepo, UsageRepo


@dataclass
class GatewayRepos:
    usage: UsageRepo | None = None
    cache: CacheRepo | None = None
    events: EventLog | None = None
    tickets: TicketRepo | None = None
    runs: RunRepo | None = None

    @classmethod
    def from_connection(cls, conn: sqlite3.Connection) -> GatewayRepos:
        return cls(UsageRepo(conn), CacheRepo(conn), EventLog(conn), TicketRepo(conn),
                   RunRepo(conn))


def _ticket_attempts(tickets: TicketRepo | None) -> Callable[[str], int] | None:
    if tickets is None:
        return None

    def attempts(key: str) -> int:
        ticket = tickets.get(key)
        return ticket.attempts if ticket is not None else 0

    return attempts


def _record_replay(provider: BaseLLMProvider, policy: Policy,
                   settings: Settings) -> BaseLLMProvider:
    """With `features.record_replay` on, record every exchange unless replaying."""
    if not policy.features.record_replay:
        if isinstance(provider, ReplayProvider):
            raise ConfigError("the replay provider needs features.record_replay")
        return provider
    if isinstance(provider, ReplayProvider | RecordingProvider):
        return provider
    return RecordingProvider(provider, settings.factory_data_dir / "recordings",
                             settings.secret_values)


def build_gateway(settings: Settings | None = None,
                  policy: Policy | PolicyStore | None = None,
                  repos: GatewayRepos | sqlite3.Connection | None = None, *,
                  provider: BaseLLMProvider | None = None,
                  config_dir: Path | None = None,
                  sleep: Callable[[float], Awaitable[None]] | None = None,
                  clock: Callable[[], float] | None = None) -> Gateway:
    """The gateway for `LLM_PROVIDER`, with budgets, cache, usage rows and events.

    `repos` may be a database connection; without repos nothing is stored (probe, tests).
    """
    settings = settings or get_settings()
    config_dir = Path(config_dir or settings.factory_config_dir)
    store = policy if policy is not None else PolicyStore(config_dir / "policy.yaml")
    get_policy = store.get if isinstance(store, PolicyStore) else (lambda: store)
    if isinstance(repos, sqlite3.Connection):
        repos = GatewayRepos.from_connection(repos)
    repos = repos or GatewayRepos()
    models = load_models(config_dir / "models.yaml")
    if provider is None:
        provider = load_provider(settings=settings, config_dir=config_dir)
    provider = _record_replay(provider, get_policy(), settings)
    router = ModelRouter(models, get_policy, _ticket_attempts(repos.tickets))
    extra = {"clock": clock} if clock is not None else {}
    return Gateway(provider, policy=get_policy, models=models, router=router,
                   cache=ResponseCache(repos.cache), runs=repos.runs, usage=repos.usage,
                   events=repos.events, tickets=repos.tickets,
                   secret_values=settings.secret_values, sleep=sleep, **extra)


__all__ = ["Gateway", "GatewayRepos", "build_gateway"]
