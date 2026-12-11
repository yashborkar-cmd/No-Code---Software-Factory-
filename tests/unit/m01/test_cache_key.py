"""T01-12: cache key and lookup/store (AC-M01-06). The gateway-level hit and miss rules
are in test_gateway_budget_cache.py."""

import pytest

from factory.llm.cache import ResponseCache, cache_key, is_cacheable
from factory.schemas.llm import LLMRequest, LLMResponse, Message
from factory.storage.migrate import open_database
from factory.storage.repos.cache import CacheRepo

BASE = {"provider": "mock", "model": "m", "prompt_version": "v1", "max_tokens": 10,
        "temperature": 0, "messages": [Message(role="user", content="hello\nworld")]}


def key(**changes):
    return cache_key(**{**BASE, **changes})


def test_ac_m01_06_key_is_stable_and_normalised():
    assert key() == key()
    assert len(key()) == 64
    crlf = [Message(role="user", content="  hello  \r\nworld\n\n")]
    assert key(messages=crlf) == key()


@pytest.mark.parametrize("change", [
    {"provider": "other"}, {"model": "m2"}, {"prompt_version": "v2"}, {"max_tokens": 11},
    {"temperature": 0.5}, {"messages": [Message(role="system", content="hello\nworld")]},
    {"messages": [Message(role="user", content="hello world")]},
])
def test_ac_m01_06_every_input_changes_the_key(change):
    assert key(**change) != key()


def request(**changes):
    data = {"agent": "developer", "messages": BASE["messages"], "max_tokens": 10,
            "prompt_version": "v1", "run_id": None, "ticket_key": None}
    data.update(changes)
    return LLMRequest(**data)


@pytest.mark.parametrize(("changes", "cacheable"), [
    ({}, True), ({"temperature": 0.1}, False), ({"cache_policy": "never"}, False)])
def test_ac_m01_06_cacheable_rule(changes, cacheable):
    assert is_cacheable(request(**changes)) is cacheable


def test_lookup_and_store(tmp_path):
    conn = open_database(tmp_path / "f.db")
    cache = ResponseCache(CacheRepo(conn))
    resp = LLMResponse(content="x", input_tokens=1, output_tokens=1, total_tokens=2,
                       token_source="provider", model="m", latency_ms=5, finish_reason="stop",
                       provider_meta={})
    assert cache.get(key()) is None
    cache.put(key(), resp)
    hit = cache.get(key())
    assert hit.cached is True and hit.content == "x"
    assert CacheRepo(conn).hits(key()) == 1
    conn.close()


def test_no_repo_means_no_cache():
    cache = ResponseCache(None)
    cache.put("k", None)
    assert cache.get("k") is None
