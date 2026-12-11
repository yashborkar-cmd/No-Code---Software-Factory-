"""T01-11: budget tracker (AC-M01-05). The gateway-level "no network call" check is in
test_gateway_budget_cache.py."""

import pytest

from factory.core.errors import BudgetExceeded
from factory.core.policy import BudgetLimits
from factory.llm.budget import BudgetTracker


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def limits(**overrides):
    data = {"max_tokens": 1000, "max_cost_usd": None, "max_seconds": 60, "max_calls": 3,
            "max_retries_per_task": 2}
    data.update(overrides)
    return BudgetLimits(**data)


def tracker(**overrides):
    clock = Clock()
    return BudgetTracker(lambda run_id: limits(**overrides), clock=clock), clock


def test_ac_m01_05_tokens_projection_exceeds():
    t, _ = tracker()
    t.check("r1", 900)
    t.record("r1", tokens=900, cost_usd=None)
    with pytest.raises(BudgetExceeded) as info:
        t.check("r1", 101)
    assert (info.value.kind, info.value.used, info.value.limit) == ("tokens", 1001, 1000)
    t.check("r1", 100)


def test_ac_m01_05_calls_limit():
    t, _ = tracker()
    for _ in range(3):
        t.check("r1", 1)
        t.record("r1", tokens=1, cost_usd=None)
    with pytest.raises(BudgetExceeded, match="calls"):
        t.check("r1", 1)


def test_ac_m01_05_wall_time_limit():
    t, clock = tracker()
    t.check("r1", 1)
    clock.now += 61
    with pytest.raises(BudgetExceeded, match="time"):
        t.check("r1", 1)


def test_ac_m01_05_cost_limit_counts_known_cost_only():
    t, _ = tracker(max_cost_usd=0.5, max_calls=10)
    t.record("r1", tokens=1, cost_usd=None)
    t.check("r1", 1)
    t.record("r1", tokens=1, cost_usd=0.5)
    with pytest.raises(BudgetExceeded, match="cost"):
        t.check("r1", 1)


def test_runs_are_independent_and_none_has_a_bucket():
    t, _ = tracker()
    t.record("r1", tokens=1000, cost_usd=None)
    t.check("r2", 1000)
    t.check(None, 1000)


def test_start_seeds_usage_and_elapsed_time():
    t, _ = tracker()
    t.start("r1", limits(max_seconds=10), elapsed_s=11)
    with pytest.raises(BudgetExceeded, match="time"):
        t.check("r1", 1)
    t.start("r2", tokens=999)
    with pytest.raises(BudgetExceeded, match="tokens"):
        t.check("r2", 2)


def test_snapshot_is_honest_about_unknown_cost():
    t, clock = tracker(max_calls=10)
    t.record("r1", tokens=10, cost_usd=0.25)
    t.record("r1", tokens=5, cost_usd=0.25, retry=True)
    clock.now += 2
    snap = t.snapshot("r1")
    assert snap["tokens"] == 15 and snap["calls"] == 2 and snap["retries"] == 1
    assert snap["cost_usd"] == 0.5 and snap["elapsed_s"] == 2
    t.record("r1", tokens=1, cost_usd=None)
    snap = t.snapshot("r1")
    assert snap["cost_usd"] is None and snap["cost_usd_known_part"] == 0.5
    assert snap["unknown_cost_calls"] == 1
