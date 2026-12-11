"""T01-04: is_truncated and the one-continuation helper (AC-M01-11)."""

import pytest

from factory.llm.parsing import CONTINUE_PROMPT, call_with_continuation, is_truncated
from factory.schemas.common import TokenSource
from factory.schemas.llm import LLMRequest, LLMResponse, Message


def resp(content, finish, tokens=(10, 5), source=TokenSource.provider):
    return LLMResponse(content=content, input_tokens=tokens[0], output_tokens=tokens[1],
                       total_tokens=None if None in tokens else sum(tokens),
                       token_source=source, model="m", latency_ms=7, finish_reason=finish,
                       provider_meta={})


class ScriptedGateway:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    async def call(self, request):
        self.requests.append(request)
        return self.responses.pop(0)


REQ = LLMRequest(agent="developer", messages=[Message(role="user", content="write")],
                 max_tokens=10, prompt_version="v1", run_id=None, ticket_key=None)


@pytest.mark.parametrize(("finish", "truncated"), [("length", True), ("max_tokens", True),
                                                   ("LENGTH", True), ("stop", False),
                                                   (None, False)])
def test_is_truncated(finish, truncated):
    assert is_truncated(resp("x", finish)) is truncated


async def test_ac_m01_11_truncated_output_triggers_exactly_one_continuation():
    gw = ScriptedGateway(resp("part one ", "length"), resp("part two", "length"),
                         resp("never", "stop"))
    out = await call_with_continuation(gw, REQ)
    assert len(gw.requests) == 2
    assert out.content == "part one part two"
    follow = gw.requests[1].messages
    assert [m.role for m in follow] == ["user", "assistant", "user"]
    assert follow[1].content == "part one " and follow[2].content == CONTINUE_PROMPT
    assert out.input_tokens == 20 and out.output_tokens == 10
    assert out.provider_meta["continuations"] == 1


async def test_ac_m01_11_complete_output_makes_one_call():
    gw = ScriptedGateway(resp("all", "stop"))
    assert (await call_with_continuation(gw, REQ)).content == "all"
    assert len(gw.requests) == 1


async def test_continuation_merge_is_honest_about_tokens():
    gw = ScriptedGateway(resp("a", "length"),
                         resp("b", "stop", tokens=(None, None), source=TokenSource.unknown))
    out = await call_with_continuation(gw, REQ)
    assert out.input_tokens is None and out.token_source == TokenSource.unknown
