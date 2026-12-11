"""T01-07: mock fault script and seeded fault probabilities (AC-M01-12)."""

import pytest

from factory.core.errors import ParseError, ProviderFatal, ProviderTimeout, RateLimited
from factory.llm.parsing import extract_json, is_truncated
from factory.llm.providers.base import ProviderRequest
from factory.llm.providers.mock import Faults, MockConfig, MockProvider
from factory.schemas.reports import ReviewReport
from tests.unit.m01.conftest import user

REQ = ProviderRequest(model="m", messages=user("review"), max_tokens=50, agent="reviewer")


def mock(repo_root, **faults):
    return MockProvider(MockConfig(seed=3, faults=Faults(**faults)), base_dir=repo_root)


async def outcome(provider):
    try:
        resp = await provider.complete(REQ)
    except RateLimited:
        return "rate_limit"
    except ProviderTimeout:
        return "timeout"
    except ProviderFatal:
        return "fatal"
    if is_truncated(resp):
        return "truncated"
    try:
        extract_json(resp.content, ReviewReport)
    except ParseError:
        return "malformed"
    return "ok"


async def test_ac_m01_12_fault_script_reproduces_each_fault(repo_root):
    script = ["ok", "rate_limit", "timeout", "malformed", "fatal", "truncated", "ok"]
    provider = mock(repo_root, script=script)
    assert [await outcome(provider) for _ in range(len(script) + 2)] == [*script, "ok", "ok"]


async def test_ac_m01_12_rate_limit_carries_retry_after(repo_root):
    provider = mock(repo_root, script=["rate_limit"], retry_after_s=2.5)
    with pytest.raises(RateLimited) as info:
        await provider.complete(REQ)
    assert info.value.retry_after_s == 2.5


async def test_ac_m01_12_truncated_has_length_finish_reason(repo_root):
    resp = await mock(repo_root, script=["truncated"]).complete(REQ)
    assert resp.finish_reason == "length"


async def test_ac_m01_12_probabilities_are_seeded(repo_root):
    probs = {"rate_limit": 0.3, "timeout": 0.2, "malformed": 0.1, "truncated": 0.1}
    first = [await outcome(p) for p in [mock(repo_root, probabilities=probs)] for _ in range(40)]
    again = mock(repo_root, probabilities=probs)
    second = [await outcome(again) for _ in range(40)]
    assert first == second
    assert {"ok", "rate_limit", "timeout"} <= set(first)
    again.reset()
    assert [await outcome(again) for _ in range(40)] == first


async def test_ac_m01_12_different_seed_differs(repo_root):
    probs = {"rate_limit": 0.5}
    a = mock(repo_root, probabilities=probs)
    b = MockProvider(MockConfig(seed=4, faults=Faults(probabilities=probs)), base_dir=repo_root)
    assert [await outcome(a) for _ in range(30)] != [await outcome(b) for _ in range(30)]


def test_unknown_fault_name_is_rejected():
    with pytest.raises(ValueError):
        Faults(script=["explode"])
