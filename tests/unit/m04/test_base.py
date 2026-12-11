"""T04-01: BaseAgent structured and code calls, repair, continuation (AC-M04-03)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from factory.agents.base import BaseAgent, parse_code, schema_hint, split_handoff
from factory.core.errors import ParseError, ProviderTimeout
from factory.schemas.common import AgentName
from factory.schemas.specs import RequirementsSpec
from tests.unit.m04.conftest import (
    ScriptedGateway,
    make_ctx,
    make_policy,
    scripted_ctx,
    write_fixture,
)


class Pair(BaseModel):
    a: int
    b: str


class Dummy(BaseAgent):
    name = AgentName.analyst
    prompt_name = "analyst"
    limits_key = "analyst"


GOOD = '```json\n{"a": 1, "b": "x"}\n```'


async def test_structured_call_parses_fenced_json():
    gw = ScriptedGateway(GOOD)
    out = await Dummy().call_structured(scripted_ctx(gw), Pair, "hello")
    assert out == Pair(a=1, b="x")
    assert gw.calls == 1


async def test_request_carries_version_tokens_run_and_ticket():
    gw = ScriptedGateway(GOOD)
    policy = make_policy()
    await Dummy().call_structured(scripted_ctx(gw, policy), Pair, "hello")
    req = gw.requests[0]
    assert req.prompt_version == "analyst@1+_shared@1"
    assert req.max_tokens == policy.agents.analyst.max_tokens
    assert (req.run_id, req.ticket_key, req.agent) == ("run-1", "LM-6", "analyst")
    assert req.messages[0].role == "system" and "<<<DATA:" in req.messages[0].content


async def test_ac_m04_03_one_repair_then_success():
    gw = ScriptedGateway("not json at all", GOOD)
    out = await Dummy().call_structured(scripted_ctx(gw), Pair, "hello")
    assert out.a == 1 and gw.calls == 2
    repair = gw.requests[1].messages
    assert repair[-2].role == "assistant" and repair[-2].content == "not json at all"
    assert "could not be parsed" in repair[-1].content and '"a":"int"' in repair[-1].content


async def test_ac_m04_03_malformed_twice_exactly_one_repair_then_parse_error():
    gw = ScriptedGateway("nope", '{"a": "x"}')
    with pytest.raises(ParseError):
        await Dummy().call_structured(scripted_ctx(gw), Pair, "hello")
    assert gw.calls == 2


async def test_repair_calls_follow_policy():
    gw = ScriptedGateway("nope")
    with pytest.raises(ParseError):
        await Dummy().call_structured(scripted_ctx(gw, make_policy(retries={"repair_calls": 0})),
                                      Pair, "hello")
    assert gw.calls == 1


async def test_truncated_output_gets_exactly_one_continuation():
    gw = ScriptedGateway(('```json\n{"a": 1, ', "length"), ('"b": "x"}\n```', "stop"))
    out = await Dummy().call_structured(scripted_ctx(gw), Pair, "hello")
    assert out == Pair(a=1, b="x") and gw.calls == 2
    assert "Continue exactly" in gw.requests[1].messages[-1].content


async def test_code_call_parses_blocks_and_handoff():
    text = ("### FILE: app/a.py\nx = 1\n### END\n"
            "### EDIT: app/b.py\n<<<<<<< SEARCH\ny = 1\n=======\ny = 2\n>>>>>>> REPLACE\n### END\n"
            "### HANDOFF\n- added a\n- changed b\n")
    out = await Dummy().call_code(scripted_ctx(ScriptedGateway(text)), "do it")
    assert [f.path for f in out.files] == ["app/a.py"]
    assert [(e.path, e.search, e.replace) for e in out.edits] == [
        ("app/b.py", "y = 1\n", "y = 2\n")]
    assert out.handoff_note == "added a\nchanged b"
    assert out.prompt_version == "analyst@1+_shared@1" and len(out.messages) == 2


async def test_code_call_without_blocks_repairs_once_then_fails():
    gw = ScriptedGateway("I would write some code here", "still nothing")
    with pytest.raises(ParseError):
        await Dummy().call_code(scripted_ctx(gw), "do it")
    assert gw.calls == 2


async def test_code_call_rejects_unsafe_paths():
    with pytest.raises(ParseError):
        await Dummy().call_code(scripted_ctx(ScriptedGateway("### FILE: ../x.py\nx\n### END\n")),
                                "do it")


def test_handoff_is_capped_at_five_lines():
    _, note = split_handoff("code\n### HANDOFF\n" + "\n".join(f"line {i}" for i in range(9)))
    assert note.splitlines() == [f"line {i}" for i in range(5)]
    assert split_handoff("no note") == ("no note", "")
    assert parse_code("### HANDOFF\nonly").handoff_note == "only"


def test_schema_hint_is_compact():
    hint = schema_hint(RequirementsSpec)
    assert hint.startswith('{"problem":"str","functional":[{"id":"str","text":"str"}]')
    assert '"impact":"low|high"' in hint and "description" not in hint
    assert len(hint) < 600


async def test_agent_timeout_raises_provider_timeout():
    policy = make_policy(agents={"analyst": {"max_tokens": 100, "timeout_s": 0.01}})
    with pytest.raises(ProviderTimeout):
        await Dummy().call_structured(scripted_ctx(ScriptedGateway(GOOD, delay_s=0.5), policy),
                                      Pair, "hello")


async def test_runs_through_the_real_gateway_on_the_mock_provider(mock_dir):
    write_fixture(mock_dir, "analyst", "pair", GOOD, match="hello")
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    assert await Dummy().call_structured(ctx, Pair, "hello") == Pair(a=1, b="x")
    assert spy.provider.received[0].agent == "analyst"
