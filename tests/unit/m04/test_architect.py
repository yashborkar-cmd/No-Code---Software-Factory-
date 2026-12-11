"""T04-13: architect output parses and follows the rules (AC-M04-03)."""

from __future__ import annotations

import json

import pytest

from factory.agents.architect import TEMPLATE_STACK, Architect
from factory.agents.types import ArchitectInput
from factory.core.errors import ParseError
from factory.schemas.project import DatabaseProfile
from tests.unit.m04.conftest import make_ctx, make_profile, write_fixture
from tests.unit.m04.samples import todo_architecture, todo_requirements


def answer(data: dict) -> str:
    return "```json\n" + json.dumps(data) + "\n```"


async def test_ac_m04_03_architect_output_parses_for_a_new_app(mock_dir):
    raw = todo_architecture().model_dump()
    raw["stack"] = "Django"                                    # not the template
    raw["endpoints"][0]["criteria_ids"] = ["AC-2", "AC-77"]    # unknown id
    raw["endpoints"][0]["method"] = "get"
    raw["modules"][1]["depends_on"] = ["models", "ghost"]
    write_fixture(mock_dir, "architect", "todo", answer(raw))
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    arch = await Architect().run(ArchitectInput(requirements=todo_requirements(),
                                                new_app=True), ctx)
    assert arch.stack == TEMPLATE_STACK
    assert arch.endpoints[0].method == "GET" and arch.endpoints[0].criteria_ids == ["AC-2"]
    assert arch.modules[1].depends_on == ["models"]
    assert arch.file_layout[:3] == ["app/main.py", "app/db.py", "app/models.py"]
    assert "app/routers/todos.py" in arch.file_layout
    req = spy.requests[0]
    assert req.agent == "architect" and req.prompt_version.startswith("architect@1+_shared@")
    assert req.max_tokens == ctx.policy.agents.architect.max_tokens
    user = req.messages[1].content
    assert "<<<DATA:requirements>>>" in user and "AC-1 (US-1)" in user
    assert "New app on the template" in user


async def test_existing_project_keeps_its_stack_and_gets_its_context(mock_dir):
    raw = todo_architecture().model_dump() | {"stack": "Express + Prisma"}
    write_fixture(mock_dir, "architect", "x", answer(raw))
    profile = make_profile(language="node", framework="express", outline="node outline",
                           database=DatabaseProfile(engine="postgres", source="schema_files",
                                                    tables=[], digest="orders(id PK)"))
    ctx, spy = make_ctx(fixtures_dir=mock_dir, profile=profile)
    arch = await Architect().run(ArchitectInput(requirements=todo_requirements(),
                                                new_app=False), ctx)
    assert arch.stack == "Express + Prisma"
    user = spy.requests[0].messages[1].content
    assert "<<<DATA:project_outline>>>\nnode outline" in user
    assert "<<<DATA:database>>>\norders(id PK)" in user and "Language: node" in user


async def test_ac_m04_03_malformed_architect_answer_one_repair_then_parse_error(mock_dir):
    write_fixture(mock_dir, "architect", "bad", answer({"stack": "x", "modules": "many"}))
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    with pytest.raises(ParseError):
        await Architect().run(ArchitectInput(requirements=todo_requirements(), new_app=True),
                              ctx)
    assert spy.calls == 2
