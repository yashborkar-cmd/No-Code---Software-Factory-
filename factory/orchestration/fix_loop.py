"""The fix loop: what a retry gets, and when to stop.

- Input to the developer: the failing tests' ids, messages and trace tails, located
  snippets for the failing frames, the related criteria, a summary of the previous
  attempt. Nothing else.
- At most `max_fixes` per task (preset `max_retries_per_task`, capped by
  `retries.fix_loop_max`). A failure whose fingerprints equal the previous attempt's
  stops early (no progress). Either way the task is parked.

A task's memory (mode, pending failures, fingerprint history) is kept in the run
workspace, so it survives restarts and graph-level retries after a merge.
"""

from __future__ import annotations

from pydantic import BaseModel

from factory.agents.types import DeveloperFixInput
from factory.onboarding.index import locate
from factory.orchestration.workspaces import RunWorkspace
from factory.sandbox.coverage import criteria_in
from factory.sandbox.fingerprint import fingerprint
from factory.schemas.plan import DevTask
from factory.schemas.reports import ReviewIssue, TestFailure, TestReport
from factory.schemas.specs import RequirementsSpec

MAX_FAILURES = 5
SNIPPETS = 3
FIX, NO_PROGRESS, EXHAUSTED = "fix", "no_progress", "exhausted"


class TaskMemory(BaseModel):
    mode: str = "build"                       # build | fix
    carry_patch: bool = False                 # re-apply the task's reverted patch first
    merged: bool = False                      # its code is in main/ (blamed after merge)
    failures: list[TestFailure] = []          # pending failure context for a fix
    history: list[list[str]] = []             # fingerprint sets of each failed attempt
    previous_summary: str = ""
    note: str = ""                            # extra note for a regeneration
    violations: int = 0
    reason: str = ""


def load_memory(ws: RunWorkspace, task_id: str) -> TaskMemory:
    return TaskMemory.model_validate(ws.load_state(f"task-{task_id}", {}))


def save_memory(ws: RunWorkspace, task_id: str, memory: TaskMemory) -> None:
    ws.save_state(f"task-{task_id}", memory.model_dump(mode="json"))


# ---- failures -------------------------------------------------------------------------

def passed(report: TestReport) -> bool:
    return report.failed == 0 and report.errors == 0 and not report.failures


def synthetic(test_id: str, message: str, file: str | None = None,
              line: int | None = None) -> TestFailure:
    return TestFailure(test_id=test_id, file=file, line=line, message=message,
                       trace_tail="", fingerprint=fingerprint(test_id, message))


def failures_of(report: TestReport) -> list[TestFailure]:
    if report.failures:
        return list(report.failures)
    return [synthetic(f"level:{report.level_reached}",
                      f"{report.level_reached} level failed ({report.failed} failed, "
                      f"{report.errors} errors)")]


def review_failures(issues: list[ReviewIssue]) -> list[TestFailure]:
    return [synthetic(f"review:{i.category}:{i.file}", i.message, file=i.file, line=i.line)
            for i in issues]


def fingerprints(failures: list[TestFailure]) -> list[str]:
    return sorted({f.fingerprint for f in failures})


def decide(memory: TaskMemory, failures: list[TestFailure], attempts: int,
           max_fixes: int) -> str:
    """`fix`, or why to park: the same fingerprints as the previous attempt
    (`no_progress`) or no fixes left (`exhausted`). Records the attempt's fingerprints."""
    current = fingerprints(failures)
    previous = memory.history[-1] if memory.history else None
    memory.history.append(current)
    if previous is not None and previous == current:
        return NO_PROGRESS
    if attempts >= max_fixes:
        return EXHAUSTED
    return FIX


# ---- the developer's fix input -------------------------------------------------------------

def fix_input(task: DevTask, failures: list[TestFailure], memory: TaskMemory,
              requirements: RequirementsSpec | None, workspace, index) -> DeveloperFixInput:
    failures = failures[:MAX_FAILURES]
    query = [f"{f.test_id} {f.message}" for f in failures]
    trace = "\n".join(f.trace_tail for f in failures if f.trace_tail) or None
    snippets = locate(index, query, traceback=trace, limit=SNIPPETS) if index else []
    wanted = set(task.criteria_ids) | {c for f in failures for c in criteria_in(f.test_id)}
    criteria = [c for c in (requirements.criteria if requirements else []) if c.id in wanted]
    return DeveloperFixInput(task=task, failures=failures, snippets=snippets,
                             criteria=criteria, previous_summary=memory.previous_summary,
                             workspace=str(workspace))


__all__ = ["EXHAUSTED", "FIX", "NO_PROGRESS", "TaskMemory", "decide", "failures_of",
           "fingerprints", "fix_input", "load_memory", "passed", "review_failures",
           "save_memory", "synthetic"]
