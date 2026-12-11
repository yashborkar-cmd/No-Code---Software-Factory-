"""Set up a run with tasks already in the merge queue, to test the queue directly."""

from __future__ import annotations

from factory.orchestration.runner import create_run
from factory.orchestration.runtime import RunContext
from factory.schemas.code import CodeChange, FileBlock
from factory.schemas.plan import DevTask, ImplementationPlan
from factory.schemas.tickets import LedgerState, TicketStatus
from tests.workflow.conftest import new_project
from tests.workflow.test_state import _profile

L = LedgerState
FULL = ["compile", "import", "lint", "contract", "acceptance", "preview"]


def queued_run(deps, tasks: dict[str, dict[str, str]],
               depends: dict[str, list[str]] | None = None) -> RunContext:
    """A new-app run whose tasks (id -> {path: content}) passed their task checks and
    wait in the merge queue, in the given order."""
    project = new_project(deps)
    profile = deps.onboard_project(project)
    epic = deps.tickets.create_epic(project.id, "E", "Build a thing")
    run = create_run(deps, project.id, epic.key)
    plan = []
    for i, tid in enumerate(tasks):
        task = DevTask(id=tid, title=f"task {tid}", kind="backend", files=sorted(tasks[tid]),
                       interfaces=[], depends_on=(depends or {}).get(tid, []),
                       criteria_ids=[], ticket_key=None)
        ticket = deps.tickets.create_task(project.id, epic.key, task, priority=i)
        plan.append(task.model_copy(update={"ticket_key": ticket.key}))
    state = {"run_id": run.id, "project_id": project.id, "epic_key": epic.key,
             "request": "Build a thing", "strategy": "parallel", "preset": "balanced",
             "profile_ref": profile.fingerprint, "plan": ImplementationPlan(tasks=plan),
             "task_profile": _profile().model_copy(update={"validation": FULL})}
    rc = RunContext(deps, state)
    rc.ws.ensure_main()
    for task in plan:
        rc.ws.start_task(task.id)
        rc.ws.apply_change(task.id, CodeChange(
            files=[FileBlock(path=p, content=c) for p, c in tasks[task.id].items()],
            edits=[], handoff_note=""))
        deps.tickets.walk(task.ticket_key, TicketStatus.in_review, "setup")
        for state_ in (L.ready, L.running, L.task_check, L.merge_queue):
            rc.ledger.move(task.ticket_key, state_)
    return rc


def ledger(rc: RunContext) -> dict[str, str]:
    return {tid: s.value for tid, s in rc.ledger.states(rc.plan).items()}


def merged_order(rc: RunContext) -> list[str]:
    return [m["task_id"] for m in rc.ws.merge_log()["merges"]]
