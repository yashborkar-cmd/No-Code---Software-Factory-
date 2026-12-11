"""T00-04: the error hierarchy from the specification."""

import pytest

from factory.core import errors as e

HIERARCHY = [
    (e.ConfigError, e.FactoryError),
    (e.ContractError, e.FactoryError),
    (e.PathViolation, e.FactoryError),
    (e.BudgetExceeded, e.FactoryError),
    (e.ProviderError, e.FactoryError),
    (e.ProviderRetryable, e.ProviderError),
    (e.RateLimited, e.ProviderRetryable),
    (e.ProviderTimeout, e.ProviderRetryable),
    (e.ProviderFatal, e.ProviderError),
    (e.ParseError, e.FactoryError),
    (e.SandboxError, e.FactoryError),
    (e.SandboxViolation, e.SandboxError),
    (e.SandboxUnavailable, e.SandboxError),
]


@pytest.mark.parametrize(("child", "parent"), HIERARCHY)
def test_hierarchy(child: type, parent: type) -> None:
    assert issubclass(child, parent)


def test_factory_error_is_exception() -> None:
    assert issubclass(e.FactoryError, Exception)


def test_fatal_is_not_retryable() -> None:
    assert not issubclass(e.ProviderFatal, e.ProviderRetryable)


def test_budget_exceeded_fields() -> None:
    err = e.BudgetExceeded("tokens", used=120, limit=100)
    assert (err.kind, err.used, err.limit) == ("tokens", 120, 100)
    assert "tokens" in str(err)


def test_rate_limited_retry_after() -> None:
    assert e.RateLimited("slow down", retry_after_s=3.0).retry_after_s == 3.0
    assert e.RateLimited("slow down").retry_after_s is None
