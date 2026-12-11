"""Typed errors for the whole factory. Raise these; never swallow exceptions silently.

Messages must never contain secret values: pass kinds, names and counts, not values.
"""

from __future__ import annotations


class FactoryError(Exception):
    """Base of every factory error."""


class ConfigError(FactoryError):
    """Invalid or missing configuration (policy, providers, models, settings)."""


class ContractError(FactoryError):
    """Data that violates a shared contract (schema or interface)."""


class PathViolation(FactoryError):
    """A path escapes its allowed root or is not an allowed source."""


class BudgetExceeded(FactoryError):
    """A run budget (tokens, cost, time, calls, retries) would be exceeded."""

    def __init__(self, kind: str, used: float, limit: float) -> None:
        self.kind = kind
        self.used = used
        self.limit = limit
        super().__init__(f"budget exceeded: {kind} used={used} limit={limit}")


class ProviderError(FactoryError):
    """Any failure talking to the LLM provider."""


class ProviderRetryable(ProviderError):
    """A transient provider failure worth retrying with backoff."""


class RateLimited(ProviderRetryable):
    """The provider rate-limited the call (HTTP 429 or equivalent)."""

    def __init__(self, message: str = "rate limited", retry_after_s: float | None = None) -> None:
        self.retry_after_s = retry_after_s
        super().__init__(message)


class ProviderTimeout(ProviderRetryable):
    """The provider did not answer in time."""


class ProviderFatal(ProviderError):
    """Auth failure, exhausted quota, unknown model: no retry, raises alert 4."""


class ParseError(FactoryError):
    """Model output could not be parsed into the expected structure."""


class SandboxError(FactoryError):
    """Base for sandbox failures."""


class SandboxViolation(SandboxError):
    """Generated code broke a sandbox rule (network, escape attempt, forbidden call)."""


class SandboxUnavailable(SandboxError):
    """No sandbox backend (Docker or subprocess) is available."""
