"""T05-10: the fix loop with the fingerprint early stop and parking (AC-M05-06)."""

from __future__ import annotations

from factory.agents.developer import Developer
from factory.agents.types import DeveloperFixInput, DeveloperInput
from factory.orchestration.deps import Agents
from factory.orchestration.fakes import FakeSandbox, failing_report, failure, mock_deps
from factory.orchestration.fix_loop import EXHAUSTED, FIX, NO_PROGRESS, TaskMemory, decide
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import TicketMarker
from tests.workflow.conftest import (
    BUG_REQUEST,
    SAMPLE_REPO,
    TODO_REQUEST,
    edit,
    run_request,
    scripted_fixtures,
)

REGRESSION = "tests/test_regression.py::test_balance_never_negative"
FIXED = "    return max(allowance - used, 0)"
MODEL_TEST = "tests/test_models.py::test_todo_model"


class SpyDeveloper(Developer):
    def __init__(self) -> None:
        self.inputs: list = []

    async def run(self, data, ctx):
        self.inputs.append(data)
        return await super().run(data, ctx)


def failing_task_checks(test_id: str, messages: list[str], *, task: str = "T1"):
    """A rule failing `test_id` in the task's own checks, one message per call; passes
    once the messages run out."""
    calls = {"n": 0}

    def rule(call):
        if call.kind != "task" or call.workspace.name != task:
            return None
        n = calls["n"]
        calls["n"] += 1
        if n >= len(messages):
            return None
        return failing_report(call.workspace, call.levels,
                              failure(test_id, messages[n], file="app/services.py", line=27,
                                      trace='File "app/services.py", line 27, in '
                                            "calculate_balance"))
    return rule


def test_decide_rules():
    memory = TaskMemory()
    f1, f2 = [failure("t::a", "alpha")], [failure("t::a", "beta")]
    assert decide(memory, f1, attempts=0, max_fixes=2) == FIX
    assert decide(memory, f2, attempts=1, max_fixes=2) == FIX
    assert decide(memory, f2, attempts=1, max_fixes=2) == NO_PROGRESS
    assert decide(TaskMemory(), f1, attempts=2, max_fixes=2) == EXHAUSTED


async def test_ac_m05_06_fix_gets_only_the_failure_context(tmp_path):
    fixtures = scripted_fixtures(tmp_path, {"developer": [
        (f"test: {REGRESSION}", edit("app/services.py", FIXED, FIXED + "  # >= 0", "ok"))]})
    spy = SpyDeveloper()
    deps = mock_deps(tmp_path / "run", fixtures_dir=fixtures, agents=Agents(developer=spy),
                     sandbox=FakeSandbox([failing_task_checks(REGRESSION, ["assert -5 == 0"])]))
    try:
        _run, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                          key="LM")
        assert outcome.status == RunStatus.done
        build, fix = spy.inputs
        assert isinstance(build, DeveloperInput) and isinstance(fix, DeveloperFixInput)
        assert [f.test_id for f in fix.failures] == [REGRESSION]
        assert "app/services.py" in {s.path for s in fix.snippets}
        assert "changed app/services.py" in fix.previous_summary
        prompt = deps.gateway.requests[-1].messages[-1].content
        assert REGRESSION in prompt and "assert -5 == 0" in prompt
        assert "stop at zero" not in prompt               # no request (beyond the title)
        assert "<<<DATA:request>>>" not in prompt
    finally:
        deps.conn.close()


async def test_ac_m05_06_identical_fingerprints_stop_early(tmp_path):
    fixtures = scripted_fixtures(tmp_path, {"developer": [
        (f"test: {REGRESSION}", edit("app/services.py", FIXED, FIXED + "  # again", "x"))]})
    always = failing_task_checks(REGRESSION, ["assert -5 == 0"] * 10)
    deps = mock_deps(tmp_path / "run", fixtures_dir=fixtures, sandbox=FakeSandbox([always]))
    try:
        _run, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                          key="LM")
        prompts = [r.prompt_version.split("@")[0] for r in deps.gateway.requests]
        assert prompts == ["developer", "developer_fix"]      # max is 2, stopped after 1
        (task,) = outcome.values["plan"].tasks
        ticket = deps.tickets.get(task.ticket_key)
        assert ticket.ledger_state == "parked" and ticket.attempts == 1
        assert "no_progress" in deps.tickets.repo.comments(ticket.key)[-1].body
        assert outcome.values["task_results"]["T1"]["status"] == "parked"
        assert outcome.status == RunStatus.failed
    finally:
        deps.conn.close()


async def test_ac_m05_06_exhaustion_parks_task_and_dependents_others_finish(tmp_path):
    fixtures = scripted_fixtures(tmp_path, {"developer": [
        (f"test: {MODEL_TEST}", edit("app/models.py", "    status: str",
                                     "    status: str\n    # retried", "retried"))]})
    rule = failing_task_checks(MODEL_TEST, ["alpha broke", "beta broke", "gamma broke"])
    deps = mock_deps(tmp_path / "run", fixtures_dir=fixtures, sandbox=FakeSandbox([rule]))
    try:
        _run, outcome = await run_request(deps, TODO_REQUEST)
        states = {t.id: deps.tickets.get(t.ticket_key) for t in outcome.values["plan"].tasks}
        assert states["T1"].ledger_state == "parked" and states["T1"].attempts == 2
        assert TicketMarker.parked in states["T1"].markers
        assert states["T2"].ledger_state == "parked"                  # depends on T1
        assert TicketMarker.blocked in states["T2"].markers
        assert states["T3"].ledger_state == "done"                    # independent
        assert "exhausted" in deps.tickets.repo.comments(states["T1"].key)[-1].body
        fixes = [r for r in deps.gateway.requests if r.prompt_version.startswith("developer_fix")]
        assert len(fixes) == 2
        assert outcome.status == RunStatus.partial
        assert "partial" not in outcome.values["labels"]              # not a budget stop
    finally:
        deps.conn.close()
