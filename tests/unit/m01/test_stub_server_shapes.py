"""T01-09: the HTTP template provider against a real local stub server, for three
response shapes (AC-M01-08)."""

import pytest
from pydantic import SecretStr

from factory.core.errors import ProviderFatal, RateLimited
from factory.llm.providers.base import ProviderRequest
from factory.llm.providers.http_template import HttpTemplateConfig, HttpTemplateProvider
from factory.schemas.common import TokenSource
from factory.schemas.llm import Message
from tests.unit.m01.stub_server import StubReply, StubServer

KEY = "sk-test-FAKEstubFAKEstubFAKEstub012345"
REQ = ProviderRequest(model="stub-model", max_tokens=20, messages=[
    Message(role="system", content="You are terse."), Message(role="user", content="Say OK")])


def make(url, **cfg):
    return HttpTemplateProvider(HttpTemplateConfig.model_validate({"name": "stub",
                                                                   "base_url": url, **cfg}),
                                SecretStr(KEY))


OPENAI_CFG = {
    "path": "/v1/chat/completions",
    "request_template": {"model": "{{model}}", "messages": "{{messages}}",
                         "max_tokens": "{{max_tokens}}", "temperature": "{{temperature}}"},
    "response_map": {"content": "choices[0].message.content",
                     "input_tokens": "usage.prompt_tokens",
                     "output_tokens": "usage.completion_tokens",
                     "total_tokens": "usage.total_tokens",
                     "finish_reason": "choices[0].finish_reason", "model": "model"},
}


async def test_ac_m01_08_openai_style_shape():
    reply = StubReply(body={"model": "stub-model-2024", "choices": [
        {"message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 9, "completion_tokens": 1, "total_tokens": 10}})
    with StubServer([reply]) as stub:
        p = make(stub.url, **OPENAI_CFG)
        out = await p.complete(REQ)
        await p.aclose()
    seen = stub.seen[0]
    assert seen.path == "/v1/chat/completions"
    assert seen.headers["Authorization"] == f"Bearer {KEY}"
    assert seen.body["messages"][0] == {"role": "system", "content": "You are terse."}
    assert seen.body["max_tokens"] == 20
    assert (out.content, out.input_tokens, out.output_tokens, out.total_tokens) == ("OK", 9, 1, 10)
    assert out.token_source == TokenSource.provider and out.model == "stub-model-2024"


async def test_ac_m01_08_custom_nested_shape():
    cfg = {
        "path": "/generate",
        "auth": {"header": "X-Token", "format": "{api_key}"},
        "headers": {"X-Client": "factory"},
        "request_template": {"engine": "{{model}}",
                             "input": {"turns": "{{messages}}",
                                       "limits": {"max_new": "{{max_tokens}}"}}},
        "message_format": {"role_key": "author", "content_key": "text"},
        "response_map": {"content": "result.outputs[0].text",
                         "input_tokens": "result.meter.in",
                         "output_tokens": "result.meter.out",
                         "finish_reason": "result.outputs[0].stop"},
    }
    reply = StubReply(body={"result": {"outputs": [{"text": "OK", "stop": "length"}],
                                       "meter": {"in": 12, "out": 2}}})
    with StubServer([reply]) as stub:
        p = make(stub.url, **cfg)
        out = await p.complete(REQ)
        await p.aclose()
    seen = stub.seen[0]
    assert seen.headers["X-Token"] == KEY and seen.headers["X-Client"] == "factory"
    assert seen.body["engine"] == "stub-model"
    assert seen.body["input"]["limits"]["max_new"] == 20
    assert seen.body["input"]["turns"][1] == {"author": "user", "text": "Say OK"}
    assert (out.content, out.input_tokens, out.output_tokens, out.total_tokens) == ("OK", 12, 2, 14)
    assert out.finish_reason == "length" and out.model == "stub-model"


async def test_ac_m01_08_provider_without_system_role():
    cfg = {**OPENAI_CFG, "capabilities": {"system_role": False}}
    reply = StubReply(body={"choices": [{"message": {"content": "OK"}}]})
    with StubServer([reply]) as stub:
        p = make(stub.url, **cfg)
        out = await p.complete(REQ)
        await p.aclose()
    assert stub.seen[0].body["messages"] == [
        {"role": "user", "content": "You are terse.\n\nSay OK"}]
    assert out.content == "OK" and out.token_source == TokenSource.unknown


async def test_stub_errors_map_to_typed_errors():
    replies = [StubReply(429, {"error": "slow"}, {"Retry-After": "3"}),
               StubReply(401, {"error": "invalid api key"})]
    with StubServer(replies) as stub:
        p = make(stub.url, **OPENAI_CFG)
        with pytest.raises(RateLimited) as info:
            await p.complete(REQ)
        assert info.value.retry_after_s == 3
        with pytest.raises(ProviderFatal):
            await p.complete(REQ)
        await p.aclose()
