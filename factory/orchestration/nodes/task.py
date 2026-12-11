"""`task_worker`: one task from claim to the merge queue (or parked).

1. Claimed by `dispatch` (ledger `running`); ticket to in_progress.
2. Developer call; the `CodeChange` applies only inside the task workspace.
3. Static safety scan (M02) on the changed files; a blocking issue is a failure.
4. Task checks (compile, import, lint, contract) in the sandbox; ticket in_review,
   ledger `task_check`.
5. Pass: ledger `merge_queue`. Fail: the fix loop (failure context only), until it
   passes, makes no progress, or runs out of fixes (then the task and its dependents
   are parked).
A sandbox violation quarantines the workspace and regenerates the task once with a
stricter note; a second one parks it.
"""

from __future__ import annotations

import asyncio
import time

from factory.agents.types import DeveloperInput
from factory.core.errors import ParseError, SandboxViolation
from factory.orchestration.fix_loop import (
    FIX,
    TaskMemory,
    decide,
    failures_of,
    fix_input,
    load_memory,
    passed,
    review_failures,
    save_memory,
    synthetic,
)
from factory.orchestration.runtime import RunContext, node
from factory.schemas.code import CodeChange
from factory.schemas.plan import DevTask
from factory.schemas.reports import TestFailure
from factory.schemas.tickets import LedgerState, TicketStatus

L = LedgerState
STRICT_NOTE = ("The previous attempt was stopped by the sandbox ({reason}). Do not spawn "
               "processes, open network connections, use large memory or loop forever.")


def summary(change: CodeChange) -> str:
    paths = [b.path for b in change.files] + [e.path for e in change.edits]
    return (f"changed {', '.join(sorted(set(paths)))}; "
            + (change.handoff_note.replace("\n", "; ") if change.handoff_note else ""))[:400]


def failure_comment(failures: list[TestFailure], decision: str) -> str:
    lines = [f"- {f.test_id}: {f.message.strip().splitlines()[0][:120] if f.message else ''}"
             for f in failures[:5]]
    return f"Checks failed ({decision}):\n" + "\n".join(lines)


class TaskRun:
    def __init__(self, rc: RunContext, task: DevTask) -> None:
        self.rc = rc
        self.task = task
        self.key = task.ticket_key
        self.memory = load_memory(rc.ws, task.id)
        self.attempts = rc.deps.tickets.get(self.key).attempts
        self.note = ""
        self.files: list[str] = []

    # ---- steps ---------------------------------------------------------------------
    async def _workspace(self):
        carry = self.memory.mode == "fix" and self.memory.carry_patch
        return await asyncio.to_thread(self.rc.ws.start_task, self.task.id, carry_patch=carry)

    async def _develop(self, workspace) -> CodeChange:
        rc, task = self.rc, self.task
        ctx = rc.agent_ctx(self.key)
        if self.memory.mode == "fix" and self.memory.failures:
            index = rc.index(workspace, f"{rc.profile.fingerprint}-{task.id}")
            data = fix_input(task, self.memory.failures, self.memory, rc.requirements,
                             workspace, index)
        else:
            notes = rc.state.get("handoff_notes") or {}
            deps_notes = {d: notes[d] for d in task.depends_on if notes.get(d)}
            if self.memory.note:
                deps_notes["factory"] = self.memory.note
            arch = rc.architecture
            data = DeveloperInput(task=task, requirements=rc.requirements, architecture=arch,
                                  code_refs=rc.state.get("code_refs") or [],
                                  handoff_notes=deps_notes,
                                  file_layout=arch.file_layout if arch else [],
                                  workspace=str(workspace))
        return await rc.call(lambda: rc.deps.agents.developer.run(data, ctx))

    def _ledger(self, *states: LedgerState) -> None:
        for state in states:
            self.rc.ledger.move(self.key, state)

    async def _attempt(self, workspace) -> list[TestFailure] | None:
        """One developer attempt and its checks. None when the task checks pass."""
        rc = self.rc
        try:
            change = await self._develop(workspace)
            changed = rc.ws.apply_change(self.task.id, change)
        except ParseError as exc:       # includes rejected output and bad edit blocks
            return [synthetic("developer:output", str(exc)[:300])]
        self.files = sorted(set(self.files) | set(changed))
        self.note = change.handoff_note
        self.memory.previous_summary = summary(change)
        if change.handoff_note:
            rc.deps.tickets.comment(self.key, "developer", change.handoff_note)
        rc.deps.tickets.move(self.key, TicketStatus.in_review,
                             "output parsed and written to the task workspace")
        self._ledger(L.task_check)
        issues = [i for i in rc.deps.safety_scan(workspace, rc.profile.language.value, changed)
                  if i.severity == "blocking"]
        if issues:
            return review_failures(issues)
        report = await rc.run_checks(workspace, rc.task_levels())
        return None if passed(report) else failures_of(report)

    async def _violation(self, exc: SandboxViolation) -> bool:
        """Quarantine and regenerate once with a stricter note. False: park."""
        rc = self.rc
        await asyncio.to_thread(rc.ws.quarantine, self.task.id)
        self.memory.violations += 1
        rc.event("sandbox_violation", task_id=self.task.id, reason=str(exc)[:200])
        if self.memory.violations > 1:
            return False
        self.memory = self.memory.model_copy(update={
            "mode": "build", "failures": [], "carry_patch": False,
            "note": STRICT_NOTE.format(reason=str(exc)[:120])})
        return True

    def _retry(self) -> None:
        if self.rc.ledger.state(self.key) != L.retry_queued:
            self._ledger(L.retry_queued)
        self._ledger(L.running)
        if self.rc.deps.tickets.get(self.key).status == TicketStatus.in_review:
            self.rc.deps.tickets.move(self.key, TicketStatus.in_progress, "a retry starts")

    def _park(self, reason: str) -> dict:
        if self.memory.merged:
            return self._abandon(reason)
        self.rc.ledger.park(self.rc.plan, self.task.id, reason)
        save_memory(self.rc.ws, self.task.id, self.memory)
        return {"status": "parked", "reason": reason}

    def _abandon(self, reason: str) -> dict:
        """The task's code is already merged: drop this fix attempt, keep that code."""
        rc = self.rc
        self._ledger(L.done)
        rc.deps.tickets.walk(self.key, TicketStatus.resolved, "fix abandoned")
        rc.deps.tickets.comment(self.key, "orchestrator",
                                f"{reason}; merged code kept, failing tests stay open as bugs")
        self.memory = self.memory.model_copy(update={"mode": "build", "failures": []})
        save_memory(rc.ws, self.task.id, self.memory)
        return {"status": "done", "reason": reason}

    # ---- the loop ------------------------------------------------------------------
    async def run(self) -> dict:
        rc = self.rc
        rc.to_in_progress(self.key, "claimed by the orchestrator")
        workspace = await self._workspace()
        while True:
            try:
                failures = await self._attempt(workspace)
            except SandboxViolation as exc:
                if not await self._violation(exc):
                    return self._park(f"sandbox violation twice: {str(exc)[:120]}")
                self._retry()
                workspace = await self._workspace()
                continue
            if failures is None:
                self._ledger(L.merge_queue)
                self.memory = self.memory.model_copy(update={
                    "mode": "build", "failures": [], "carry_patch": False, "note": "",
                    "merged": False})
                save_memory(rc.ws, self.task.id, self.memory)
                return {"status": "merge_queue"}
            decision = decide(self.memory, failures, self.attempts, rc.max_fixes)
            rc.deps.tickets.comment(self.key, "orchestrator", failure_comment(failures,
                                                                              decision))
            if decision != FIX:
                return self._park(f"fix loop stopped: {decision}")
            self.attempts += 1
            rc.deps.tickets.update(self.key, attempts=self.attempts)
            code_applied = not failures[0].test_id.startswith("developer:")
            self.memory = self.memory.model_copy(update={
                "mode": "fix" if code_applied else self.memory.mode, "failures": failures})
            save_memory(rc.ws, self.task.id, self.memory)
            self._retry()


class TaskNodes:
    deps: object

    @node
    async def task_worker(self, rc: RunContext) -> dict:
        task = rc.task(rc.state["task_id"])
        started = time.time()
        run = TaskRun(rc, task)
        outcome = await run.run()
        outcome.update(attempts=run.attempts, files=run.files, started=started,
                       finished=time.time())
        patch: dict = {"task_results": {task.id: outcome}}
        if run.note:
            patch["handoff_notes"] = {task.id: run.note}
        return patch


__all__ = ["TaskMemory", "TaskNodes", "TaskRun"]
