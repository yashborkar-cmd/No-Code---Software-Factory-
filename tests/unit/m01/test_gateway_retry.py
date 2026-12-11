"""T01-14: retry with backoff, Retry-After, fatal passthrough (AC-M01-03, AC-M01-04)."""

import pytest

from factory.core.errors import ProviderFatal, ProviderRetryable, ProviderTimeout, RateLimited
from factory.llm.gateway import Gateway
from tests.unit.m01.conftest import make_policy, make_request

RETRIES = {"provider_max_attempts": 4, "backoff_base_s": 1.0, "backoff_max_s": 5.0}


def gateway(provider, models, fake_time, **policy):
    return Gateway(provider, policy=make_policy(retries=RETRIES, **policy), models=models,
                   sleep=fake_time.sleep, clock=fake_time.clock)


async def test_ac_m01_03_rate_limit_and_timeout_retry_with_backoff(make_mock, models, fake_time):
    mock = make_mock(script=["rate_limit", "timeout", "rate_limit", "ok"])
    out = await gateway(mock, models, fake_time).call(make_request())
    assert out.content and mock.calls == 4
    base = [1.0, 2.0, 4.0]
    assert len(fake_time.slept) == 3
    for slept, expected in zip(fake_time.slept, base, strict=True):
        assert expected <= slept <= expected * 1.25


async def test_ac_m01_03_backoff_is_capped(make_mock, models, fake_time):
    gw = gateway(make_mock(), models, fake_time)
    assert 5.0 <= gw.backoff_s(10) <= 6.25


async def test_ac_m01_03_retry_after_is_honoured(make_mock, models, fake_time):
    mock = make_mock(script=["rate_limit", "ok"], retry_after_s=12)
    await gateway(mock, models, fake_time).call(make_request())
    assert fake_time.slept == [12]


async def test_ac_m01_03_gives_up_after_max_attempts(make_mock, models, fake_time):
    mock = make_mock(script=["timeout"] * 10)
    with pytest.raises(ProviderTimeout):
        await gateway(mock, models, fake_time).call(make_request())
    assert mock.calls == 4 and len(fake_time.slept) == 3


@pytest.mark.parametrize("script", [["fatal"], ["timeout", "fatal", "ok"]])
async def test_ac_m01_04_fatal_is_not_retried(make_mock, models, fake_time, script):
    mock = make_mock(script=script)
    with pytest.raises(ProviderFatal):
        await gateway(mock, models, fake_time).call(make_request())
    assert mock.calls == script.index("fatal") + 1


async def test_server_errors_are_retried(models, fake_time):
    from tests.unit.m01.test_registry import EchoProvider

    class Flaky(EchoProvider):
        calls = 0

        async def complete(self, req):
            self.calls += 1
            if self.calls < 3:
                raise ProviderRetryable("HTTP 503")
            return await super().complete(req)

    from factory.llm.providers.base import Capabilities

    flaky = Flaky("flaky", Capabilities(), None)
    out = await gateway(flaky, models, fake_time).call(make_request("echo me"))
    assert out.content == "echo me" and flaky.calls == 3


async def test_malformed_body_is_retried_then_fatal(models, fake_time):
    from factory.core.errors import ParseError
    from factory.llm.providers.base import Capabilities
    from tests.unit.m01.test_registry import EchoProvider

    class Broken(EchoProvider):
        calls = 0

        async def complete(self, req):
            self.calls += 1
            raise ParseError("no content")

    broken = Broken("broken", Capabilities(), None)
    with pytest.raises(ProviderFatal, match="malformed"):
        await gateway(broken, models, fake_time).call(make_request())
    assert broken.calls == 4


async def test_slow_provider_times_out_per_call(models):
    import asyncio

    from factory.llm.providers.base import Capabilities
    from tests.unit.m01.test_registry import EchoProvider

    class Slow(EchoProvider):
        async def complete(self, req):
            await asyncio.sleep(5)

    slept = []

    async def no_sleep(s):
        slept.append(s)

    gw = Gateway(Slow("slow", Capabilities(), None), models=models, sleep=no_sleep,
                 policy=make_policy(timeouts={"llm_call_s": 0.01},
                                    retries={**RETRIES, "provider_max_attempts": 2}))
    with pytest.raises(ProviderTimeout):
        await gw.call(make_request())
    assert len(slept) == 1


def test_rate_limited_is_retryable():
    assert issubclass(RateLimited, ProviderRetryable)
