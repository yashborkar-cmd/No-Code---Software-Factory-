"""T04-07: developer build mode: file and edit blocks, handoff, scope checks (AC-M04-06)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from factory.agents.developer import Developer, check_edits
from factory.agents.types import DeveloperInput, OutputRejected
from factory.schemas.code import EditBlock
from factory.schemas.plan import DevTask
from tests.unit.m04.conftest import REPO, make_ctx, write_fixture
from tests.unit.m04.samples import todo_architecture, todo_requirements

TODOS = """### FILE: app/routers/todos.py
from fastapi import APIRouter

router = APIRouter()


@router.get("/todos")
def list_todos() -> list[dict]:
    return []
### END
"""
MAIN_EDIT = """### EDIT: app/main.py
<<<<<<< SEARCH
app.include_router(health.router)
=======
app.include_router(health.router)
app.include_router(todos.router)
>>>>>>> REPLACE
### END
"""
HANDOFF = "### HANDOFF\n- todos router at app/routers/todos.py\n- GET /todos\n"


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    target = tmp_path / "ws"
    shutil.copytree(REPO / "templates" / "fastapi_sqlite", target)
    return target


def task(**changes) -> DevTask:
    data = {"id": "T2", "title": "Module todos", "kind": "backend",
            "files": ["app/routers/todos.py", "app/main.py"],
            "interfaces": ["GET /todos", "POST /todos"], "depends_on": ["T1"],
            "criteria_ids": ["AC-1", "AC-2"], "ticket_key": "LM-7"}
    data.update(changes)
    return DevTask(**data)


def dev_input(workspace: Path, **changes) -> DeveloperInput:
    data = {"task": task(), "requirements": todo_requirements(),
            "architecture": todo_architecture(), "workspace": str(workspace),
            "file_layout": todo_architecture().file_layout,
            "handoff_notes": {"T1": "todos table in app/db.py SCHEMA"}}
    data.update(changes)
    return DeveloperInput(**data)


async def test_ac_m04_06_build_output_parses_into_code_change(mock_dir, workspace):
    write_fixture(mock_dir, "developer", "build", TODOS + MAIN_EDIT + HANDOFF, match="TASK T2")
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    change = await Developer().run(dev_input(workspace), ctx)
    assert [f.path for f in change.files] == ["app/routers/todos.py"]
    assert [e.path for e in change.edits] == ["app/main.py"]
    assert change.handoff_note == "todos router at app/routers/todos.py\nGET /todos"
    assert spy.calls == 1
    req = spy.requests[0]
    assert req.prompt_version.startswith("developer@1+_shared@")
    assert req.max_tokens == ctx.policy.agents.developer.max_tokens


async def test_build_prompt_has_minimal_context(mock_dir, workspace):
    write_fixture(mock_dir, "developer", "build", TODOS + HANDOFF, match="TASK T2")
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    await Developer().run(dev_input(workspace), ctx)
    prompt = spy.requests[0].messages[1].content
    assert "<<<DATA:spec>>>" in prompt and "AC-1" in prompt and "AC-3" not in prompt
    assert "<<<DATA:file:app/main.py>>>" in prompt and "include_router(health.router)" in prompt
    assert "<<<DATA:handoff:T1>>>\ntodos table in app/db.py SCHEMA" in prompt
    assert "Language: python" in prompt and "Layout (new files allowed here)" in prompt
    assert "<<<DATA:file:app/routers/todos.py>>>" not in prompt   # does not exist yet


async def test_ac_m04_06_ambiguous_edit_gets_one_retry(mock_dir, workspace):
    (workspace / "app" / "main.py").write_text(
        "x = 1\nx = 1\napp.include_router(health.router)\n", encoding="utf-8")
    ambiguous = "### EDIT: app/main.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n" \
                ">>>>>>> REPLACE\n### END\n"
    write_fixture(mock_dir, "developer", "a_build", ambiguous + HANDOFF, match="TASK T2")
    write_fixture(mock_dir, "developer", "b_retry", MAIN_EDIT, match="could not be applied")
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    change = await Developer().run(dev_input(workspace), ctx)
    assert spy.calls == 2
    retry = spy.requests[1].messages[-1].content
    assert "found 2 times (ambiguous)" in retry and "<<<DATA:file:app/main.py>>>" in retry
    assert [e.search for e in change.edits] == ["app.include_router(health.router)\n"]


async def test_ac_m04_06_missing_search_text_rejected_after_one_retry(mock_dir, workspace):
    missing = "### EDIT: app/main.py\n<<<<<<< SEARCH\nnot in the file\n=======\ny\n" \
              ">>>>>>> REPLACE\n### END\n"
    write_fixture(mock_dir, "developer", "a_build", missing, match="TASK T2")
    write_fixture(mock_dir, "developer", "b_retry", missing, match="could not be applied")
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    with pytest.raises(OutputRejected, match="SEARCH text not found"):
        await Developer().run(dev_input(workspace), ctx)
    assert spy.calls == 2


@pytest.mark.parametrize("answer", [
    "### FILE: app/db.py\nx = 1\n### END\n",              # existing file outside the task
    "### FILE: scripts/tool.py\nx = 1\n### END\n",         # new file outside the layout
    "### EDIT: app/db.py\n<<<<<<< SEARCH\nimport os\n=======\nimport sys\n"
    ">>>>>>> REPLACE\n### END\n",                          # edit outside the task
])
async def test_ac_m04_06_out_of_scope_paths_rejected(mock_dir, workspace, answer):
    write_fixture(mock_dir, "developer", "build", answer, match="TASK T2")
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    with pytest.raises(OutputRejected, match="outside the task's scope"):
        await Developer().run(dev_input(workspace), ctx)
    assert spy.calls == 1


async def test_new_file_inside_the_layout_is_allowed(mock_dir, workspace):
    answer = "### FILE: app/routers/helpers.py\nx = 1\n### END\n"
    write_fixture(mock_dir, "developer", "build", answer, match="TASK T2")
    ctx, _ = make_ctx(fixtures_dir=mock_dir)
    change = await Developer().run(dev_input(workspace), ctx)
    assert [f.path for f in change.files] == ["app/routers/helpers.py"]


def test_check_edits_applies_edits_to_one_file_in_order(workspace):
    edits = [EditBlock(path="app/main.py", search="health.router)", replace="health.router)#a"),
             EditBlock(path="app/main.py", search="health.router)#a", replace="ok")]
    assert check_edits(edits, str(workspace)) == []
    problems = check_edits([EditBlock(path="nope.py", search="x", replace="y")],
                           str(workspace))
    assert problems[0].reason == "file does not exist"
