"""Concurrency cap and an optional requests-per-minute token bucket."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

Sleep = Callable[[float], Awaitable[None]]


class RateLimiter:
    """Token bucket: at most `requests_per_minute` calls per minute, bursts up to that
    number. `None` disables it."""

    def __init__(self, requests_per_minute: int | None, *,
                 clock: Callable[[], float] = time.monotonic, sleep: Sleep | None = None) -> None:
        self.rpm = requests_per_minute
        self._clock = clock
        self._sleep = sleep or asyncio.sleep
        self._capacity = float(requests_per_minute or 0)
        self._tokens = self._capacity
        self._updated = clock()
        self._lock = asyncio.Lock()

    def _refill(self) -> None:
        now = self._clock()
        rate = self._capacity / 60.0
        self._tokens = min(self._capacity, self._tokens + (now - self._updated) * rate)
        self._updated = now

    async def acquire(self) -> float:
        """Wait for a slot; returns the seconds waited."""
        if not self.rpm:
            return 0.0
        waited = 0.0
        async with self._lock:
            self._refill()
            while self._tokens < 1:
                delay = (1 - self._tokens) / (self._capacity / 60.0)
                await self._sleep(delay)
                waited += delay
                self._refill()
            self._tokens -= 1
        return waited


class CallLimiter:
    """At most `max_in_flight` provider calls at once, plus the provider's rate limit."""

    def __init__(self, max_in_flight: int, requests_per_minute: int | None = None, *,
                 clock: Callable[[], float] = time.monotonic, sleep: Sleep | None = None) -> None:
        self.max_in_flight = max_in_flight
        self.semaphore = asyncio.Semaphore(max_in_flight)
        self.rate = RateLimiter(requests_per_minute, clock=clock, sleep=sleep)
        self.in_flight = 0
        self.peak = 0

    async def __aenter__(self) -> CallLimiter:
        await self.semaphore.acquire()
        try:
            await self.rate.acquire()
        except BaseException:
            self.semaphore.release()
            raise
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.in_flight -= 1
        self.semaphore.release()
