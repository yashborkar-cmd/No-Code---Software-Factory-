"""Gateway-level budget and cache rules (AC-M01-05, AC-M01-06)."""

import pytest

from factory.core.errors import BudgetExceeded
from factory.llm.cache import ResponseCache
from factory.llm.gateway import Gateway
from factory.storage.repos.cache import CacheRepo
from tests.unit.m01.conftest import make_policy, make_request


def gateway(provider, models, fake_time, db=None, **policy):
    return Gateway(provider, policy=make_policy(**policy), models=models,
                   cache=ResponseCache(CacheRepo(db) if db is not None else None),
                   sleep=fake_time.sleep, clock=fake_time.clock)


async def test_ac_m01_05_over_token_budget_raises_without_network_call(make_mock, models,
                                                                       fake_time):
    mock = make_mock()
    gw = gateway(mock, models, fake_time, budgets={"balanced": {"max_tokens": 150}})
    with pytest.raises(BudgetExceeded) as info:
        await gw.call(make_request("x" * 400, max_tokens=60))  # 100 + 60 > 150
    assert info.value.kind == "tokens"
    assert mock.received == []


async def test_ac_m01_05_call_budget_raises_without_network_call(make_mock, models, fake_time):
    mock = make_mock()
    gw = gateway(mock, models, fake_time, budgets={"balanced": {"max_calls": 2}})
    await gw.call(make_request("a", cache_policy="never"))
    await gw.call(make_request("b", cache_policy="never"))
    with pytest.raises(BudgetExceeded, match="calls"):
        await gw.call(make_request("c", cache_policy="never"))
    assert len(mock.received) == 2


async def test_ac_m01_05_retries_stop_at_the_budget(make_mock, models, fake_time):
    mock = make_mock(script=["timeout"] * 10)
    gw = gateway(mock, models, fake_time, budgets={"balanced": {"max_calls": 2}})
    with pytest.raises(BudgetExceeded):
        await gw.call(make_request())
    assert mock.calls == 2


async def test_ac_m01_05_time_budget(make_mock, models, fake_time):
    mock = make_mock()
    gw = gateway(mock, models, fake_time, budgets={"balanced": {"max_seconds": 10}})
    await gw.call(make_request("a"))
    fake_time.now += 11
    with pytest.raises(BudgetExceeded, match="time"):
        await gw.call(make_request("b"))
    assert len(mock.received) == 1


async def test_ac_m01_06_identical_deterministic_requests_hit_the_cache(make_mock, models,
                                                                        fake_time, db):
    mock = make_mock()
    gw = gateway(mock, models, fake_time, db)
    first = await gw.call(make_request("same"))
    second = await gw.call(make_request("same"))
    assert mock.calls == 1
    assert first.cached is False and second.cached is True
    assert second.content == first.content


@pytest.mark.parametrize("changes", [{"temperature": 0.7}, {"cache_policy": "never"}])
async def test_ac_m01_06_nondeterministic_requests_never_hit(make_mock, models, fake_time, db,
                                                            changes):
    mock = make_mock()
    gw = gateway(mock, models, fake_time, db)
    await gw.call(make_request("same", **changes))
    await gw.call(make_request("same", **changes))
    assert mock.calls == 2
    assert db.execute("SELECT COUNT(*) FROM llm_cache").fetchone()[0] == 0


async def test_failed_calls_are_not_cached(make_mock, models, fake_time, db):
    mock = make_mock(script=["fatal", "ok"])
    gw = gateway(mock, models, fake_time, db)
    with pytest.raises(Exception):  # noqa: B017
        await gw.call(make_request("same"))
    await gw.call(make_request("same"))
    assert mock.calls == 2


async def test_missing_counts_are_estimated(make_mock, models, fake_time):
    from factory.schemas.common import TokenSource

    out = await gateway(make_mock(report_usage=False), models, fake_time).call(
        make_request("abcdefgh"))
    assert out.token_source == TokenSource.estimated
    assert out.input_tokens == 2 and out.total_tokens == out.input_tokens + out.output_tokens
