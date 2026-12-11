"""T05-21: bisect in the merge queue behind `features.bisect` (AC-M05-07)."""

from __future__ import annotations

from factory.orchestration.fakes import FakeSandbox, fail_when, mock_deps
from factory.orchestration.fix_loop import load_memory
from factory.orchestration.merge_queue import MergeQueue
from factory.orchestration.workspaces import read_file
from factory.schemas.tickets import TicketStatus
from tests.workflow.conftest import make_policy
from tests.workflow.mergeutil import ledger, merged_order, queued_run

TASKS = {"T1": {"app/a.py": "A = 1\n"}, "T2": {"app/b.py": "BAD = 2\n"},
         "T3": {"app/c.py": "C = 3\n"}}


def _deps(tmp_path, bisect: bool):
    sandbox = FakeSandbox([fail_when("app/b.py", "BAD", "tests/test_b.py::test_b", "boom",
                                     kind="main")])
    return mock_deps(tmp_path, sandbox=sandbox,
                     policy=make_policy(features={"bisect": bisect}))


async def test_ac_m05_07_bisect_finds_the_breaking_task_among_three(tmp_path):
    deps = _deps(tmp_path, bisect=True)
    try:
        rc = queued_run(deps, TASKS)
        queue = MergeQueue(rc)
        await queue.run()
        assert ledger(rc) == {"T1": "done", "T2": "retry_queued", "T3": "done"}
        # only the breaking task is reopened, with its failure context
        t2 = deps.tickets.get(rc.plan.tasks[1].ticket_key)
        assert t2.status == TicketStatus.in_progress and t2.attempts == 1
        memory = load_memory(rc.ws, "T2")
        assert memory.mode == "fix" and memory.carry_patch
        assert [f.test_id for f in memory.failures] == ["tests/test_b.py::test_b"]
        for key in (rc.plan.tasks[0].ticket_key, rc.plan.tasks[2].ticket_key):
            assert deps.tickets.get(key).status == TicketStatus.resolved
        # the others stay merged; main is green without T2
        assert read_file(rc.ws.main, "app/a.py") == "A = 1\n"
        assert read_file(rc.ws.main, "app/c.py") == "C = 3\n"
        assert read_file(rc.ws.main, "app/b.py") is None
        assert merged_order(rc) == ["T1", "T3"] and rc.ws.merge_log()["green"] == 2
        # one batch check, T1 alone (green), T2 alone (red), then T3
        assert queue.checks == 4
    finally:
        deps.conn.close()


async def test_bisect_passes_the_whole_batch_with_one_check(tmp_path):
    deps = _deps(tmp_path, bisect=True)
    try:
        rc = queued_run(deps, {"T1": TASKS["T1"], "T3": TASKS["T3"]})
        queue = MergeQueue(rc)
        await queue.run()
        assert ledger(rc) == {"T1": "done", "T3": "done"} and queue.checks == 1
    finally:
        deps.conn.close()


async def test_without_the_flag_each_merge_is_checked_on_its_own(tmp_path):
    deps = _deps(tmp_path, bisect=False)
    try:
        rc = queued_run(deps, TASKS)
        queue = MergeQueue(rc)
        await queue.run()
        assert ledger(rc) == {"T1": "done", "T2": "retry_queued", "T3": "done"}
        assert queue.checks == 3
    finally:
        deps.conn.close()


async def test_full_run_with_bisect_on(tmp_path):
    from factory.schemas.runs import RunStatus
    from tests.workflow.conftest import TODO_REQUEST, run_request

    deps = mock_deps(tmp_path, policy=make_policy(features={"bisect": True}))
    try:
        _, outcome = await run_request(deps, TODO_REQUEST)
        assert outcome.status == RunStatus.done
        merges = [c for c in deps.sandbox.calls if c.kind == "main"]
        assert len(merges) == 1 + 2 + 1      # baseline, batch {T1, T3}, T2, integration
    finally:
        deps.conn.close()
