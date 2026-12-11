"""The merge queue: integrate tasks into `main/` one at a time with full checks.

- Tasks enter in dependency order. A merge applies the task's patch set onto `main/`,
  then runs full checks (all levels, all tests, baseline tests).
- Conflict (the patch does not apply): the task is reopened against the current `main/`
  (counts as a retry).
- Failure after merging X: `features.bisect` off blames X. With it on, the queued tasks
  are merged together and checked once; on failure the queue reverts to the last green
  snapshot and re-applies them (binary split when more than 2) to find the first failing
  one, blames it and keeps the others merged.
- A blamed task's patch is reverted and the task goes back to the fix loop; if it cannot
  be fixed (no progress, no fixes left) the patch stays discarded and the task is parked.
  A baseline test that passed before and fails now is a regression.
"""

from __future__ import annotations

from factory.orchestration.fix_loop import (
    FIX,
    TaskMemory,
    decide,
    failures_of,
    load_memory,
    passed,
    save_memory,
)
from factory.orchestration.runtime import RunContext
from factory.schemas.plan import DevTask
from factory.schemas.reports import TestFailure, TestReport
from factory.schemas.tickets import LedgerState, TicketStatus

L = LedgerState


def dependency_order(tasks: list[DevTask]) -> list[DevTask]:
    """Stable topological order (plan order among independent tasks)."""
    ids = {t.id for t in tasks}
    done: set[str] = set()
    ordered: list[DevTask] = []
    pending = list(tasks)
    while pending:
        for task in pending:
            if all(d in done or d not in ids for d in task.depends_on):
                ordered.append(task)
                done.add(task.id)
                pending.remove(task)
                break
        else:                      # a cycle cannot happen (validated plan); keep order
            ordered += pending
            break
    return ordered


def regressions(rc: RunContext, failures: list[TestFailure]) -> list[str]:
    baseline = rc.profile.baseline
    before = set(baseline.passed) if baseline else set()
    return sorted({f.test_id for f in failures if f.test_id in before})


def requeue(rc: RunContext, task: DevTask, failures: list[TestFailure], *,
            carry_patch: bool, park_reason: str, park: bool = True) -> bool:
    """Send a blamed task back to the fix loop with the failure context. When the fix
    loop would stop: park it (its patch was discarded) or, with `park=False`, leave its
    merged code in place and say so on the ticket. True when it was requeued."""
    key = task.ticket_key
    memory = load_memory(rc.ws, task.id)
    attempts = rc.deps.tickets.get(key).attempts
    decision = decide(memory, failures, attempts, rc.max_fixes)
    if decision != FIX:
        save_memory(rc.ws, task.id, memory)
        if park:
            rc.ledger.park(rc.plan, task.id, f"{park_reason} ({decision})")
        else:
            rc.deps.tickets.comment(key, "orchestrator",
                                    f"{park_reason}; fix loop stopped ({decision}), "
                                    "merged code kept")
        return False
    rc.deps.tickets.update(key, attempts=attempts + 1)
    save_memory(rc.ws, task.id, memory.model_copy(update={
        "mode": "fix", "failures": failures, "carry_patch": carry_patch, "note": "",
        "merged": not carry_patch}))
    reopen(rc, task, "checks failed after merging; fix with the failure context")
    return True


def reopen(rc: RunContext, task: DevTask, reason: str) -> None:
    """Ledger `retry_queued`; the ticket goes back to work (a merged one is reopened)."""
    rc.ledger.move(task.ticket_key, L.retry_queued)
    status = rc.deps.tickets.get(task.ticket_key).status
    if status == TicketStatus.resolved:
        rc.deps.tickets.move(task.ticket_key, TicketStatus.todo, reason)
    elif status == TicketStatus.in_review:
        rc.deps.tickets.move(task.ticket_key, TicketStatus.in_progress, reason)


class MergeQueue:
    def __init__(self, rc: RunContext) -> None:
        self.rc = rc
        self.ws = rc.ws
        self.checks = 0

    async def check(self) -> TestReport:
        self.checks += 1
        return await self.rc.run_checks(self.ws.main, self.rc.full_levels())

    # ---- outcomes ----------------------------------------------------------------------
    def _done(self, task: DevTask) -> None:
        self.rc.ledger.move(task.ticket_key, L.done)
        self.rc.deps.tickets.move(task.ticket_key, TicketStatus.resolved,
                                  "task checks and its merge passed")
        self.rc.event("merged", task_id=task.id)

    def _conflict(self, task: DevTask, paths: list[str]) -> None:
        rc = self.rc
        key = task.ticket_key
        attempts = rc.deps.tickets.get(key).attempts
        rc.deps.tickets.comment(key, "orchestrator",
                                f"Merge conflict in {', '.join(paths)}; rebuilding on main.")
        if attempts >= rc.max_fixes:
            rc.ledger.park(rc.plan, task.id, "merge conflict, no retries left")
            return
        rc.deps.tickets.update(key, attempts=attempts + 1)
        memory = load_memory(self.ws, task.id)
        save_memory(self.ws, task.id, memory.model_copy(update={
            "mode": "build", "failures": [], "carry_patch": False,
            "reason": "conflict"}))
        reopen(rc, task, "merge conflict")

    def _blame(self, task: DevTask, report: TestReport) -> None:
        failures = failures_of(report)
        regressed = regressions(self.rc, failures)
        reason = ("regression of baseline tests " + ", ".join(regressed[:3])
                  + "; patch discarded") if regressed else "full checks failed after merge"
        self.rc.event("merge_failed", task_id=task.id, regressions=regressed)
        requeue(self.rc, task, failures, carry_patch=True, park_reason=reason)

    # ---- merging -----------------------------------------------------------------------
    def _apply(self, task: DevTask) -> bool:
        result = self.ws.apply_patch(self.ws.load_patch(task.id))
        if not result.ok:
            self._conflict(task, result.conflicts)
            return False
        self.ws.record_merge(task.id, result.preimage)
        return True

    async def run(self) -> None:
        queued = dependency_order(self.rc.ledger.with_state(self.rc.plan, L.merge_queue))
        if not queued:
            return
        if self.rc.policy.features.bisect and len(queued) > 1:
            await self._batch(queued)
            return
        for task in queued:
            await self._one(task)

    async def _one(self, task: DevTask) -> None:
        if not self._apply(task):
            return
        number = len(self.ws.merge_log()["merges"])
        report = await self.check()
        if passed(report):
            self.ws.mark_green()
            self._done(task)
            return
        self.ws.undo_to(number - 1)
        self._blame(task, report)

    async def _batch(self, queued: list[DevTask]) -> None:
        merged = [t for t in queued if self._apply(t)]
        if not merged:
            return
        report = await self.check()
        if passed(report):
            self.ws.mark_green()
            for task in merged:
                self._done(task)
            return
        await self._bisect(merged, report)

    async def _bisect(self, merged: list[DevTask], report: TestReport) -> None:
        """Revert to the last green snapshot; re-apply halves (one at a time when two or
        fewer remain) until the first failing task is found; keep the others."""
        self.ws.undo_to(self.ws.merge_log()["green"])
        remaining = list(merged)
        while len(remaining) > 1:
            half = remaining[:len(remaining) // 2] if len(remaining) > 2 else remaining[:1]
            mark = len(self.ws.merge_log()["merges"])
            applied = [t for t in half if self._apply(t)]
            result = await self.check()
            if passed(result):
                self.ws.mark_green()
                for task in applied:
                    self._done(task)
                remaining = remaining[len(half):]
            else:
                self.ws.undo_to(mark)
                report = result
                remaining = half
        culprit = remaining[0]
        self.rc.event("bisect", culprit=culprit.id, checks=self.checks)
        rest = [t for t in merged if t is not culprit
                and self.rc.ledger.state(t.ticket_key) == L.merge_queue]
        self._blame(culprit, report)
        if rest:
            await self._batch(rest)


__all__ = ["MergeQueue", "TaskMemory", "dependency_order", "regressions", "reopen",
           "requeue"]
