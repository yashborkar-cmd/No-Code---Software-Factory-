"""T05-09: the merge queue without bisect; conflicts; the regression guard (AC-M05-08)."""

from __future__ import annotations

from factory.orchestration.fakes import FakeSandbox, fail_when, mock_deps
from factory.orchestration.fix_loop import load_memory
from factory.orchestration.merge_queue import MergeQueue, dependency_order
from factory.orchestration.workspaces import read_file
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import TicketMarker, TicketStatus
from tests.workflow.conftest import (
    BUG_REQUEST,
    SAMPLE_REPO,
    edit,
    run_request,
    scripted_fixtures,
)
from tests.workflow.mergeutil import ledger, merged_order, queued_run

HEALTH = "tests/test_health.py::test_health"


def test_dependency_order_is_stable():
    from factory.schemas.plan import DevTask

    def t(tid, deps=()):
        return DevTask(id=tid, title=tid, kind="backend", files=[], interfaces=[],
                       depends_on=list(deps), criteria_ids=[], ticket_key=None)
    order = dependency_order([t("T2", ["T1"]), t("T3"), t("T1")])
    assert [x.id for x in order] == ["T3", "T1", "T2"]


async def test_tasks_merge_one_at_a_time_with_full_checks(deps):
    rc = queued_run(deps, {"T1": {"app/a.py": "A = 1\n"}, "T2": {"app/b.py": "B = 2\n"}},
                    depends={"T2": ["T1"]})
    before = len(deps.sandbox.calls)
    queue = MergeQueue(rc)
    await queue.run()
    assert merged_order(rc) == ["T1", "T2"] and queue.checks == 2
    calls = deps.sandbox.calls[before:]
    assert [c.levels for c in calls] == [["compile", "import", "lint", "contract",
                                          "acceptance"]] * 2
    assert ledger(rc) == {"T1": "done", "T2": "done"}
    assert deps.tickets.get(rc.plan.tasks[0].ticket_key).status == TicketStatus.resolved
    assert rc.ws.merge_log()["green"] == 2
    assert read_file(rc.ws.main, "app/b.py") == "B = 2\n"


async def test_conflict_reopens_the_task_against_current_main(deps):
    rc = queued_run(deps, {"T1": {"app/main.py": "app = 'one'\n"},
                           "T2": {"app/main.py": "app = 'two'\n"}})
    await MergeQueue(rc).run()
    assert ledger(rc) == {"T1": "done", "T2": "retry_queued"}
    t2 = deps.tickets.get(rc.plan.tasks[1].ticket_key)
    assert t2.status == TicketStatus.in_progress and t2.attempts == 1     # counts as a retry
    memory = load_memory(rc.ws, "T2")
    assert (memory.mode, memory.reason) == ("build", "conflict")
    assert read_file(rc.ws.main, "app/main.py") == "app = 'one'\n"
    assert "conflict" in deps.tickets.repo.comments(t2.key)[-1].body


async def test_failed_merge_reverts_the_patch_and_sends_it_to_the_fix_loop(tmp_path):
    sandbox = FakeSandbox([fail_when("app/b.py", "BAD", "tests/test_b.py::test_b", "boom",
                                     kind="main")])
    deps = mock_deps(tmp_path, sandbox=sandbox)
    rc = queued_run(deps, {"T1": {"app/a.py": "A = 1\n"}, "T2": {"app/b.py": "BAD\n"}})
    await MergeQueue(rc).run()
    assert ledger(rc) == {"T1": "done", "T2": "retry_queued"}
    assert read_file(rc.ws.main, "app/b.py") is None             # reverted
    memory = load_memory(rc.ws, "T2")
    assert memory.mode == "fix" and memory.carry_patch
    assert [f.test_id for f in memory.failures] == ["tests/test_b.py::test_b"]
    deps.conn.close()


async def test_ac_m05_08_unfixable_regression_discards_the_patch(tmp_path):
    """The fix breaks a baseline test; the fix loop cannot restore it: the patch is
    discarded and the task parked."""
    baseline = "tests/test_leaves.py::test_balance"
    fixtures = scripted_fixtures(tmp_path, {"developer": [
        ("test: tests/test_leaves.py::test_balance",
         edit("app/services.py", "    return max(allowance - used, 0)",
                              "    return max(allowance - used, 0)  # clamp", "kept")),
    ]})
    sandbox = FakeSandbox([fail_when("app/services.py", "max(allowance", baseline,
                                     "assert 0 == -5", kind="main")])
    deps = mock_deps(tmp_path / "run", sandbox=sandbox, fixtures_dir=fixtures)
    try:
        run, outcome = await run_request(deps, BUG_REQUEST, kind="local", path=SAMPLE_REPO,
                                         key="LM")
        profile = deps.projects.get_profile(run.project_id)
        assert baseline in profile.baseline.passed
        (task,) = outcome.values["plan"].tasks
        ticket = deps.tickets.get(task.ticket_key)
        assert ticket.ledger_state == "parked" and TicketMarker.parked in ticket.markers
        comments = " ".join(c.body for c in deps.tickets.repo.comments(task.ticket_key))
        assert "regression of baseline tests" in comments and "patch discarded" in comments
        main = deps.workspaces_root / run.project_id / "runs" / run.id / "main"
        assert "max(" not in read_file(main, "app/services.py")      # patch discarded
        assert outcome.status == RunStatus.failed                   # nothing delivered
        prompts = [r.prompt_version.split("@")[0] for r in deps.gateway.requests]
        assert prompts == ["developer", "developer_fix"]      # one fix, no progress
    finally:
        deps.conn.close()
