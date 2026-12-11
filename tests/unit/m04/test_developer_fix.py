"""T04-08: developer fix mode with minimal context (AC-M04-07)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from factory.agents.developer import Developer
from factory.agents.types import DeveloperFixInput, OutputRejected
from factory.llm.tokens import estimate
from factory.onboarding.index import CodeRef
from factory.schemas.plan import DevTask
from factory.schemas.reports import TestFailure
from tests.unit.m04.conftest import REPO, make_ctx, make_profile, write_fixture
from tests.unit.m04.samples import todo_requirements

FIX = """### EDIT: app/services.py
<<<<<<< SEARCH
    return allowance - used
=======
    return max(allowance - used, 0)
>>>>>>> REPLACE
### END
### HANDOFF
- balance can no longer go negative
"""


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    target = tmp_path / "ws"
    shutil.copytree(REPO / "fixtures" / "repos" / "python_fastapi", target)
    return target


def fix_input(workspace: Path, **changes) -> DeveloperFixInput:
    trace = "\n".join(f"frame line {i}" for i in range(40))
    data = {
        "task": DevTask(id="T1", title="Fix balance", kind="fix", files=["app/services.py"],
                        interfaces=[], depends_on=[], criteria_ids=["AC-1"], ticket_key=None),
        "failures": [TestFailure(test_id="tests/test_leaves.py::test_ac_1_balance",
                                 file="tests/test_leaves.py", line=9,
                                 message="assert -2 == 0", trace_tail=trace,
                                 fingerprint="a" * 40)],
        "snippets": [CodeRef(path="app/services.py", symbol="calculate_balance", start=25,
                             end=27, root=str(workspace))],
        "criteria": [todo_requirements().criteria[0]],
        "previous_summary": "Changed the allowance default (did not help).",
        "workspace": str(workspace)}
    data.update(changes)
    return DeveloperFixInput(**data)


async def test_ac_m04_07_fix_prompt_holds_only_failure_context(mock_dir, workspace):
    write_fixture(mock_dir, "developer", "fix", FIX, match="Fix the failures")
    profile = make_profile(outline="OUTLINE-MARKER: big project outline")
    ctx, spy = make_ctx(fixtures_dir=mock_dir, profile=profile)
    change = await Developer().run(fix_input(workspace), ctx)
    assert change.files == [] and [e.path for e in change.edits] == ["app/services.py"]
    assert change.handoff_note == "balance can no longer go negative"

    req = spy.requests[0]
    assert req.prompt_version.startswith("developer_fix@1+_shared@")
    assert req.max_tokens == ctx.policy.agents.developer_fix.max_tokens
    prompt = req.messages[1].content
    for expected in ("<<<DATA:failures>>>", "tests/test_leaves.py::test_ac_1_balance",
                     "assert -2 == 0", "frame line 39", "<<<DATA:criteria>>>", "AC-1: Given",
                     "<<<DATA:code>>>", "   26 |     \"\"\"Remaining leave days.\"\"\"",
                     "<<<DATA:previous_attempt>>>", "did not help"):
        assert expected in prompt
    for absent in ("frame line 24", "OUTLINE-MARKER", "Language:", "Layout", "<<<DATA:spec>>>",
                   "LeaveService", "AC-2"):
        assert absent not in prompt
    assert estimate(prompt) < 400


async def test_fix_mode_rejects_file_blocks(mock_dir, workspace):
    write_fixture(mock_dir, "developer", "fix", "### FILE: app/services.py\nx = 1\n### END\n",
                  match="Fix the failures")
    ctx, _ = make_ctx(fixtures_dir=mock_dir)
    with pytest.raises(OutputRejected, match="edit blocks only"):
        await Developer().run(fix_input(workspace), ctx)


async def test_fix_mode_may_edit_the_failing_test_file_but_nothing_else(mock_dir, workspace):
    line = "from app.services import LeaveService, calculate_balance"
    test_edit = (f"### EDIT: tests/test_leaves.py\n<<<<<<< SEARCH\n{line}\n=======\n"
                 f"{line}  # noqa\n>>>>>>> REPLACE\n### END\n")
    write_fixture(mock_dir, "developer", "fix", test_edit, match="Fix the failures")
    ctx, _ = make_ctx(fixtures_dir=mock_dir)
    change = await Developer().run(fix_input(workspace), ctx)
    assert [e.path for e in change.edits] == ["tests/test_leaves.py"]

    write_fixture(mock_dir, "developer", "fix", FIX.replace("app/services.py", "app/main.py"),
                  match="Fix the failures")
    ctx, _ = make_ctx(fixtures_dir=mock_dir)
    with pytest.raises(OutputRejected, match="outside the task's scope"):
        await Developer().run(fix_input(workspace), ctx)
