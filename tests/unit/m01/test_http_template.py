"""T01-08: HTTP template provider: rendering, response map, error map, system-role folding
(AC-M01-08). Uses httpx.MockTransport; the real local stub server is in T01-09."""

import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from pydantic import SecretStr

from factory.core.errors import (
    ConfigError,
    ParseError,
    ProviderFatal,
    ProviderRetryable,
    ProviderTimeout,
    RateLimited,
)
from factory.llm.providers.base import ProviderRequest
from factory.llm.providers.http_template import (
    HttpTemplateConfig,
    HttpTemplateProvider,
    fold_system,
    parse_retry_after,
    render_template,
    resolve_path,
)
from factory.schemas.common import TokenSource
from factory.schemas.llm import Message

KEY = "sk-test-FAKEkeyFAKEkeyFAKEkey0123456789"
OPENAI_OK = {"model": "gpt-x", "choices": [{"message": {"content": "hi"},
                                            "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}}


def config(**overrides):
    base = {
        "name": "test", "base_url": "https://llm.example.invalid/v1",
        "path": "/chat/completions",
        "request_template": {"model": "{{model}}", "messages": "{{messages}}",
                             "max_tokens": "{{max_tokens}}", "temperature": "{{temperature}}",
                             "meta": "agent call for {{model}}"},
        "response_map": {"content": "choices[0].message.content",
                         "input_tokens": "usage.prompt_tokens",
                         "output_tokens": "usage.completion_tokens",
                         "total_tokens": "usage.total_tokens",
                         "finish_reason": "choices[0].finish_reason", "model": "model"},
    }
    base.update(overrides)
    return HttpTemplateConfig.model_validate(base)


def provider(handler, key=KEY, **overrides):
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    p = HttpTemplateProvider(config(**overrides), SecretStr(key) if key else None,
                             transport=httpx.MockTransport(wrapped))
    p.seen = seen
    return p


REQ = ProviderRequest(model="m1", max_tokens=50, temperature=0.2, messages=[
    Message(role="system", content="be brief"), Message(role="user", content="hello")])


def test_render_template_keeps_types():
    out = render_template({"a": "{{x}}", "b": ["{{ y }}"], "c": "n={{x}}", "d": 3},
                          {"x": 5, "y": [{"k": 1}]})
    assert out == {"a": 5, "b": [[{"k": 1}]], "c": "n=5", "d": 3}
    with pytest.raises(ConfigError):
        render_template("{{nope}}", {})


@pytest.mark.parametrize(("path", "expected"), [
    ("a.b[0].c", 1), ("a.b[1]", None), ("a.x", None), ("a.b[0].c.d", None), ("", None),
    ("list[0]", "z")])
def test_resolve_path(path, expected):
    assert resolve_path({"a": {"b": [{"c": 1}]}, "list": ["z"]}, path) == expected


def test_fold_system():
    folded = fold_system(REQ.messages)
    assert [m.role for m in folded] == ["user"]
    assert folded[0].content == "be brief\n\nhello"
    assert fold_system([Message(role="system", content="s")])[0].role == "user"


async def test_ac_m01_08_openai_style_request_and_response():
    p = provider(lambda r: httpx.Response(200, json=OPENAI_OK))
    out = await p.complete(REQ)
    sent = p.seen[0]
    assert str(sent.url) == "https://llm.example.invalid/v1/chat/completions"
    assert sent.headers["Authorization"] == f"Bearer {KEY}"
    body = json.loads(sent.content)
    assert body["messages"] == [{"role": "system", "content": "be brief"},
                                {"role": "user", "content": "hello"}]
    assert body["max_tokens"] == 50 and body["temperature"] == 0.2
    assert body["meta"] == "agent call for m1"
    assert (out.content, out.input_tokens, out.output_tokens, out.total_tokens) == ("hi", 3, 1, 4)
    assert out.token_source == TokenSource.provider
    assert out.model == "gpt-x" and out.finish_reason == "stop"


async def test_ac_m01_08_no_system_role_folds_system_message():
    p = provider(lambda r: httpx.Response(200, json=OPENAI_OK),
                 capabilities={"system_role": False})
    await p.complete(REQ)
    assert json.loads(p.seen[0].content)["messages"] == [
        {"role": "user", "content": "be brief\n\nhello"}]


async def test_custom_message_keys_and_auth_header():
    p = provider(lambda r: httpx.Response(200, json={"out": {"text": "ok"}}),
                 message_format={"role_key": "speaker", "content_key": "text"},
                 auth={"header": "x-api-key", "format": "{api_key}"},
                 response_map={"content": "out.text"})
    out = await p.complete(REQ)
    assert p.seen[0].headers["x-api-key"] == KEY
    assert json.loads(p.seen[0].content)["messages"][1] == {"speaker": "user", "text": "hello"}
    assert out.token_source == TokenSource.unknown and out.input_tokens is None
    assert out.model == "m1"


async def test_missing_api_key_is_fatal_before_sending():
    p = provider(lambda r: httpx.Response(200, json=OPENAI_OK), key=None)
    with pytest.raises(ProviderFatal, match="LLM_API_KEY"):
        await p.complete(REQ)
    assert p.seen == []


async def test_no_auth_needs_no_key():
    p = provider(lambda r: httpx.Response(200, json=OPENAI_OK), key=None, auth=None)
    assert (await p.complete(REQ)).content == "hi"


@pytest.mark.parametrize(("status", "body", "error"), [
    (429, "slow down", RateLimited),
    (429, '{"error": {"code": "insufficient_quota"}}', ProviderFatal),
    (500, "oops", ProviderRetryable), (503, "busy", ProviderRetryable),
    (599, "odd", ProviderRetryable),
    (400, "bad", ProviderFatal), (401, "no", ProviderFatal), (403, "no", ProviderFatal),
    (404, "model not found", ProviderFatal), (418, "teapot", ProviderFatal),
    (502, "Invalid API key", ProviderFatal),
])
async def test_error_map(status, body, error):
    p = provider(lambda r: httpx.Response(status, text=body))
    with pytest.raises(error):
        await p.complete(REQ)


async def test_rate_limit_reads_retry_after():
    p = provider(lambda r: httpx.Response(429, headers={"Retry-After": "7"}, text="x"))
    with pytest.raises(RateLimited) as info:
        await p.complete(REQ)
    assert info.value.retry_after_s == 7


def test_parse_retry_after_date_and_garbage():
    future = format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)
    assert 20 < parse_retry_after(future) <= 30
    assert parse_retry_after("soon") is None and parse_retry_after(None) is None
    assert parse_retry_after("-3") == 0


async def test_timeouts_and_connection_errors_are_retryable():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderTimeout):
        await provider(timeout).complete(REQ)
    with pytest.raises(ProviderRetryable) as info:
        await provider(refused).complete(REQ)
    assert not isinstance(info.value, ProviderTimeout)


async def test_missing_content_raises_parse_error_with_redacted_excerpt():
    body = {"echo_key": KEY, "padding": "x" * 2000}
    p = provider(lambda r: httpx.Response(200, json=body))
    with pytest.raises(ParseError) as info:
        await p.complete(REQ)
    message = str(info.value)
    assert KEY not in message and "[REDACTED:" in message
    assert len(message) < 800


async def test_error_messages_never_contain_the_key():
    p = provider(lambda r: httpx.Response(401, text=f"bad key {KEY}"))
    with pytest.raises(ProviderFatal) as info:
        await p.complete(REQ)
    assert KEY not in str(info.value)


def test_invalid_config_is_config_error(tmp_path):
    from factory.core.settings import Settings

    with pytest.raises(ConfigError):
        HttpTemplateProvider.from_config({"name": "x", "base_url": "u"}, settings=Settings(),
                                         base_dir=tmp_path)
