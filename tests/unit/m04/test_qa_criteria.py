"""T04-10: criteria tests for pytest and Jest; bug drafts by fingerprint (AC-M04-09)."""

from __future__ import annotations

import pytest

from factory.agents.qa import QAEngineer, criteria_in_names
from factory.agents.types import OutputRejected, QACriteriaInput
from factory.schemas.plan import DevTask, ImplementationPlan
from factory.schemas.reports import TestFailure, TestReport
from tests.unit.m04.conftest import make_ctx, make_profile, write_fixture
from tests.unit.m04.samples import todo_architecture, todo_requirements

PYTEST_FILE = """### FILE: tests/test_criteria.py
def test_ac_1_creates_todo(client):
    assert client.post("/todos", json={"title": "a"}).status_code == 201


def test_ac_2_lists_todos(client):
    assert client.get("/todos").status_code == 200


def test_ac_3_deletes_todo(client):
    assert client.delete("/todos/1").status_code in (204, 404)
### END
### HANDOFF
AC-1, AC-2 and AC-3 covered.
"""
JEST_FILE = """### FILE: test/todos.test.js
const request = require("supertest");
const app = require("../src/app");

test("AC-1: creates a todo", async () => {
  expect((await request(app).post("/todos").send({title: "a"})).status).toBe(201);
});
it("AC-2 lists todos", async () => {
  expect((await request(app).get("/todos")).status).toBe(200);
});
test(`AC-3: deletes a todo`, async () => {
  expect((await request(app).delete("/todos/1")).status).toBe(204);
});
### END
"""


def qa_input(**changes) -> QACriteriaInput:
    data = {"criteria": todo_requirements().criteria, "architecture": todo_architecture(),
            "existing_test_style": "def test_health(client):\n    assert client.get('/health')"}
    data.update(changes)
    return QACriteriaInput(**data)


async def test_ac_m04_09_pytest_criteria_tests_carry_ac_ids(mock_dir):
    write_fixture(mock_dir, "qa", "pytest", PYTEST_FILE, match="Language: python")
    ctx, spy = make_ctx(fixtures_dir=mock_dir, profile=make_profile())
    change = await QAEngineer().run(qa_input(), ctx)
    assert [f.path for f in change.files] == ["tests/test_criteria.py"]
    assert criteria_in_names(change.files) == {"AC-1", "AC-2", "AC-3"}
    assert "untested" not in change.handoff_note and spy.calls == 1
    req = spy.requests[0]
    assert req.agent == "qa" and req.prompt_version.startswith("qa_criteria@1+_shared@")
    assert req.max_tokens == ctx.policy.agents.qa.max_tokens
    system, user = req.messages[0].content, req.messages[1].content
    assert "test framework (pytest)" in system and "test_ac_<n>_<what>" in system
    assert "<<<DATA:criteria>>>" in user and "<<<DATA:test_style>>>" in user
    assert "<<<DATA:contract>>>" in user and "DELETE /todos/{todo_id}" in user


async def test_ac_m04_09_jest_criteria_tests_carry_ac_ids(mock_dir):
    write_fixture(mock_dir, "qa", "jest", JEST_FILE, match="Language: node")
    profile = make_profile(language="node", framework="express", package_manager="npm",
                           test_command="npx jest")
    ctx, spy = make_ctx(fixtures_dir=mock_dir, profile=profile)
    change = await QAEngineer().run(qa_input(existing_test_style=None), ctx)
    assert criteria_in_names(change.files) == {"AC-1", "AC-2", "AC-3"}
    assert 'test("AC-1: <what>", ...)' in spy.requests[0].messages[0].content


async def test_missing_criterion_gets_one_repair(mock_dir):
    partial = PYTEST_FILE.replace("def test_ac_3_deletes_todo", "def test_deletes_todo")
    write_fixture(mock_dir, "qa", "a_first", partial, match="Write the criteria tests now.")
    write_fixture(mock_dir, "qa", "b_repair", PYTEST_FILE, match="No test name contains")
    ctx, spy = make_ctx(fixtures_dir=mock_dir, profile=make_profile())
    change = await QAEngineer().run(qa_input(), ctx)
    assert spy.calls == 2 and "AC-3" in spy.requests[1].messages[-1].content
    assert criteria_in_names(change.files) == {"AC-1", "AC-2", "AC-3"}


async def test_still_missing_after_repair_is_reported_not_hidden(mock_dir):
    partial = PYTEST_FILE.replace("def test_ac_3_deletes_todo", "def test_deletes_todo")
    write_fixture(mock_dir, "qa", "any", partial)
    ctx, spy = make_ctx(fixtures_dir=mock_dir, profile=make_profile())
    change = await QAEngineer().run(qa_input(), ctx)
    assert spy.calls == 2 and change.handoff_note.endswith("untested: AC-3")


async def test_criteria_tests_must_be_test_files(mock_dir):
    write_fixture(mock_dir, "qa", "any", "### FILE: app/main.py\nx = 1\n### END\n")
    ctx, _ = make_ctx(fixtures_dir=mock_dir, profile=make_profile())
    with pytest.raises(OutputRejected, match="outside the test folders"):
        await QAEngineer().run(qa_input(), ctx)


def failure(test_id: str, fingerprint: str, file: str | None = None, trace: str = "",
            message: str = "assert 500 == 201") -> TestFailure:
    return TestFailure(test_id=test_id, file=file, line=3 if file else None, message=message,
                       trace_tail=trace, fingerprint=fingerprint)


def plan() -> ImplementationPlan:
    def task(task_id, files, criteria):
        return DevTask(id=task_id, title=task_id, kind="backend", files=files, interfaces=[],
                       depends_on=[], criteria_ids=criteria, ticket_key=None)

    return ImplementationPlan(tasks=[task("T1", ["app/db.py"], []),
                                     task("T2", ["app/routers/todos.py"], ["AC-1", "AC-2"]),
                                     task("T3", ["static/index.html"], ["AC-3"])])


def test_ac_m04_09_one_bug_draft_per_fingerprint():
    trace = 'File "/work/app/routers/todos.py", line 12, in create\nKeyError: title'
    report = TestReport(
        passed=3, failed=4, errors=0, skipped=0, duration_s=1.0, level_reached="acceptance",
        criteria_coverage={}, isolation="docker",
        failures=[failure("tests/test_criteria.py::test_ac_1_creates_todo", "f1", trace=trace),
                  failure("tests/test_contract.py::test_contract_post_todos_201_ac_1", "f1",
                          trace=trace),
                  failure("tests/test_criteria.py::test_ac_3_deletes_todo", "f2",
                          message="assert 404 == 204"),
                  failure("tests/test_db.py::test_schema", "f3", file="app/db.py",
                          message="no such table")])
    drafts = QAEngineer.report(report, plan())
    assert [d.fingerprint for d in drafts] == ["f1", "f2", "f3"]
    first, second, third = drafts
    assert first.criteria_ids == ["AC-1"] and first.suspected_task_id == "T2"
    assert first.title == ("tests/test_criteria.py::test_ac_1_creates_todo fails: "
                           "assert 500 == 201 (+1 more)")
    assert "test_contract_post_todos_201_ac_1" in first.description
    assert second.criteria_ids == ["AC-3"] and second.suspected_task_id == "T3"
    assert third.criteria_ids == [] and third.suspected_task_id == "T1"
    assert QAEngineer.report(report)[0].suspected_task_id is None


def test_bug_draft_description_is_redacted():
    leaked = "sk-ant-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"
    report = TestReport(passed=0, failed=1, errors=0, skipped=0, duration_s=1.0,
                        level_reached="acceptance", criteria_coverage={}, isolation="docker",
                        failures=[failure("t::x", "f9", message=f"bad key {leaked}")])
    (draft,) = QAEngineer.report(report)
    assert leaked not in draft.description and "[REDACTED:" in draft.description
    assert leaked not in draft.title
