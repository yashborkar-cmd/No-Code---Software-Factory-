"""T04-14: combined analyst + architect call for features (AC-M04-03)."""

from __future__ import annotations

import json

import pytest

from factory.agents.spec_combined import CombinedSpecAgent
from factory.agents.types import CombinedSpecInput
from factory.core.errors import ParseError
from tests.unit.m04.conftest import make_ctx, make_profile, write_fixture
from tests.unit.m04.samples import todo_architecture, todo_requirements


def combined(requirements: dict, architecture: dict) -> str:
    return "```json\n" + json.dumps({"requirements": requirements,
                                     "architecture": architecture}) + "\n```"


async def test_ac_m04_03_combined_output_parses_with_reduced_size(mock_dir):
    req = todo_requirements().model_dump()
    req["stories"] = [dict(req["stories"][0], id=f"US-{i}", criteria_ids=[]) for i in range(1, 7)]
    req["questions"] = [{"text": "Which font?", "blocking": True, "impact": "high",
                         "default_answer": "The current font."}]
    arch = todo_architecture().model_dump() | {"stack": "FastAPI (existing)"}
    write_fixture(mock_dir, "analyst", "combined", combined(req, arch),
                  match="Write the combined spec now.")
    ctx, spy = make_ctx(fixtures_dir=mock_dir, profile=make_profile())
    spec = await CombinedSpecAgent().run(
        CombinedSpecInput(request="Add to-do deletion", routes=["GET /todos"]), ctx)
    assert len(spec.requirements.stories) == 4
    assert not spec.requirements.questions[0].blocking
    assert spec.architecture.stack == "FastAPI (existing)"
    assert spy.calls == 1
    req_sent = spy.requests[0]
    assert req_sent.agent == "analyst"
    assert req_sent.prompt_version.startswith("spec_combined@1+_shared@")
    assert req_sent.max_tokens == ctx.policy.agents.spec_combined.max_tokens
    user = req_sent.messages[1].content
    assert "<<<DATA:request>>>" in user and "<<<DATA:existing_routes>>>" in user
    assert "<<<DATA:project_outline>>>" in user


async def test_ac_m04_03_malformed_combined_answer_one_repair_then_parse_error(mock_dir):
    write_fixture(mock_dir, "analyst", "combined",
                  combined(todo_requirements().model_dump(), {"stack": "x"}),
                  match="Write the combined spec now.")
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    with pytest.raises(ParseError):
        await CombinedSpecAgent().run(CombinedSpecInput(request="Add x"), ctx)
    assert spy.calls == 2
