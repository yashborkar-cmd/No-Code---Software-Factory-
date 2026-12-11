"""T04-12: analyst output and alert-7 question rules (AC-M04-03, AC-M04-04)."""

from __future__ import annotations

import json

import pytest

from factory.agents.analyst import Analyst, high_impact_questions, is_alert7
from factory.agents.types import AnalystInput
from factory.core.errors import ParseError
from factory.schemas.specs import RequirementsSpec
from tests.unit.m04.conftest import make_ctx, write_fixture
from tests.unit.m04.samples import todo_requirements


def answer(spec: RequirementsSpec | dict) -> str:
    data = spec.model_dump() if isinstance(spec, RequirementsSpec) else spec
    return "Here you go:\n```json\n" + json.dumps(data, indent=1) + "\n```\n"


def question(text: str, blocking: bool = True, impact: str = "high") -> dict:
    return {"text": text, "blocking": blocking, "impact": impact,
            "default_answer": "Use the most restrictive option."}


async def test_ac_m04_03_analyst_output_parses_into_requirements(mock_dir):
    write_fixture(mock_dir, "analyst", "todo", answer(todo_requirements()))
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    spec = await Analyst().run(AnalystInput(request="Build a to-do app", outline="outline",
                                            database_digest="todos(id PK)",
                                            routes=["GET /health"]), ctx)
    assert spec == todo_requirements() and spy.calls == 1
    req = spy.requests[0]
    assert req.prompt_version.startswith("analyst@1+_shared@")
    assert req.max_tokens == ctx.policy.agents.analyst.max_tokens
    assert "at most 8 stories and 20 criteria" in req.messages[0].content
    user = req.messages[1].content
    for label in ("request", "project_outline", "database", "existing_routes"):
        assert f"<<<DATA:{label}>>>" in user


async def test_ac_m04_03_malformed_analyst_answer_one_repair_then_parse_error(mock_dir):
    write_fixture(mock_dir, "analyst", "broken", '```json\n{"problem": "x", "stories": [\n```')
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    with pytest.raises(ParseError):
        await Analyst().run(AnalystInput(request="Build a to-do app"), ctx)
    assert spy.calls == 2
    assert "could not be parsed" in spy.requests[1].messages[-1].content


ALERT7 = [
    "The request says managers approve leave but also that no approval is needed: "
    "which one? (contradiction)",
    "Should employees see each other's salary?",
    "Which payment provider should refunds use?",
    "Who can delete another user's to-dos: only admins?",
    "May we store customers' home address and date of birth?",
]
NOT_ALERT7 = [
    "Which colour should the header be?",
    "Should the list be sorted by title or by date?",
    "How many to-dos per page?",
]


@pytest.mark.parametrize("text", ALERT7)
def test_alert7_categories(text):
    assert is_alert7(text)


@pytest.mark.parametrize("text", NOT_ALERT7)
def test_ordinary_questions_are_not_alert7(text):
    assert not is_alert7(text)


async def test_ac_m04_04_blocking_high_only_for_alert7_categories(mock_dir):
    spec = todo_requirements().model_dump()
    spec["questions"] = ([question(t) for t in ALERT7] + [question(t) for t in NOT_ALERT7]
                         + [question("Should titles be unique?", blocking=True, impact="low")])
    write_fixture(mock_dir, "analyst", "questions", answer(spec))
    ctx, _ = make_ctx(fixtures_dir=mock_dir)
    result = await Analyst().run(AnalystInput(request="Leave and payroll app"), ctx)
    assert [q.text for q in high_impact_questions(result)] == ALERT7
    downgraded = [q for q in result.questions if q.text in NOT_ALERT7]
    assert all(not q.blocking and q.impact == "low" for q in downgraded)
    assert not result.questions[-1].blocking
    for text in NOT_ALERT7:
        assert f"Use the most restrictive option. (assumed for: {text})" in result.assumptions


async def test_story_and_criteria_caps_keep_links_consistent(mock_dir):
    spec = todo_requirements().model_dump()
    spec["stories"] = [dict(spec["stories"][0], id=f"US-{i}", criteria_ids=[f"AC-{i}", "AC-99"])
                       for i in range(1, 7)]
    spec["criteria"] = [dict(spec["criteria"][0], id=f"AC-{i}", story_id=f"US-{i}")
                        for i in range(1, 7)]
    spec["criteria"].append(dict(spec["criteria"][0], id="AC-50", story_id="US-1"))
    write_fixture(mock_dir, "analyst", "big", answer(spec))
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    result = await Analyst().run(AnalystInput(request="x", complexity="simple"), ctx)
    assert "at most 4 stories and 10 criteria" in spy.requests[0].messages[0].content
    assert [s.id for s in result.stories] == ["US-1", "US-2", "US-3", "US-4"]
    assert [c.id for c in result.criteria] == ["AC-1", "AC-2", "AC-3", "AC-4", "AC-50"]
    assert result.stories[0].criteria_ids == ["AC-1", "AC-50"]
    assert result.stories[3].criteria_ids == ["AC-4"]
