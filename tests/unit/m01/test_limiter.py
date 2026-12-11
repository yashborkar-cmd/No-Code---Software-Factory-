"""T01-13: concurrency semaphore and requests-per-minute limiter."""

import asyncio

from factory.llm.limiter import CallLimiter, RateLimiter


class FakeTime:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def clock(self):
        return self.now

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


async def test_semaphore_caps_calls_in_flight():
    limiter = CallLimiter(2)

    async def work():
        async with limiter:
            await asyncio.sleep(0.01)

    await asyncio.gather(*(work() for _ in range(6)))
    assert limiter.peak == 2 and limiter.in_flight == 0


async def test_rate_limiter_allows_burst_then_waits():
    t = FakeTime()
    rl = RateLimiter(60, clock=t.clock, sleep=t.sleep)
    for _ in range(60):
        assert await rl.acquire() == 0
    waited = await rl.acquire()
    assert abs(waited - 1.0) < 1e-6  # one request per second at 60 rpm


async def test_rate_limiter_refills_over_time():
    t = FakeTime()
    rl = RateLimiter(6, clock=t.clock, sleep=t.sleep)
    for _ in range(6):
        await rl.acquire()
    t.now += 30  # half a minute refills 3 slots
    for _ in range(3):
        assert await rl.acquire() == 0
    assert await rl.acquire() > 0


async def test_no_rate_limit_never_waits():
    t = FakeTime()
    rl = RateLimiter(None, clock=t.clock, sleep=t.sleep)
    for _ in range(1000):
        await rl.acquire()
    assert t.slept == []


async def test_call_limiter_applies_rate_limit():
    t = FakeTime()
    limiter = CallLimiter(3, 2, clock=t.clock, sleep=t.sleep)
    for _ in range(3):
        async with limiter:
            pass
    assert sum(t.slept) == 30.0
