"""`review` (Code Reviewer on everything the run changed) and `preview`.

Blocking issues go back to the task that owns the file (once per the fix loop's rules);
a blocking security issue that cannot be fixed delivers the run labelled `unsafe` and
marks the owner ticket `unsafe`.
"""

from __future__ import annotations

from factory.agents.types import ReviewerInput
from factory.orchestration.fix_loop import review_failures
from factory.orchestration.merge_queue import requeue
from factory.orchestration.runtime import RunContext, node
from factory.orchestration.workspaces import read_file
from factory.schemas.code import FileBlock
from factory.schemas.reports import ReviewIssue
from factory.schemas.tickets import LedgerState, TicketMarker, TicketStatus, TicketType


def owners(rc: RunContext) -> dict[str, str]:
    """Changed file -> the merged task that changed it last."""
    found: dict[str, str] = {}
    for merge in rc.ws.merge_log()["merges"]:
        for path in rc.ws.load_patch(merge["task_id"]).files:
            found[path] = merge["task_id"]
    return found


def _key(issue: ReviewIssue) -> tuple:
    return issue.category, issue.file, issue.line


class ReviewNodes:
    deps: object

    @node
    async def review(self, rc: RunContext) -> dict:
        ws = rc.ws
        changed = ws.changed_files()
        blocks = [FileBlock(path=p, content=c) for p, c in changed.items() if c is not None]
        previous = {p: c for p in changed if (c := read_file(ws.base, p)) is not None}
        safety = rc.deps.safety_scan(ws.main, rc.profile.language.value, sorted(changed))
        base = rc.base_index()
        data = ReviewerInput(
            changed_files=blocks, previous_contents=previous, plan=rc.plan,
            architecture=rc.architecture, safety_issues=safety,
            index=rc.index(ws.main, f"{rc.profile.fingerprint}-review"),
            baseline_routes=[f"{r.method} {r.path}" for r in base.routes] if base else [],
            complexity=rc.task_profile.complexity, llm_review_allowed=rc.limits.llm_review,
            budget_remaining=rc.state.get("stop_reason") is None)
        report = await rc.call(lambda: rc.deps.agents.reviewer.run(data, rc.agent_ctx()))
        designs = rc.deps.tickets.of_epic(rc.project_id, rc.epic_key, TicketType.design)
        for design in designs:
            rc.deps.tickets.walk(design.key, TicketStatus.in_review, "review started")
        blocking = [i for i in report.issues if i.severity == "blocking"]
        if not blocking:
            for design in designs:
                rc.deps.tickets.walk(design.key, TicketStatus.resolved, "the review passed")
            return {"review": report, "next": "preview"}
        return {"review": report, **self._blocking(rc, blocking, safety)}

    @staticmethod
    def _blocking(rc: RunContext, blocking: list[ReviewIssue],
                  safety: list[ReviewIssue]) -> dict:
        owner_of = owners(rc)
        done = {t.id for t in rc.ledger.with_state(rc.plan, LedgerState.done)}
        security = {_key(i) for i in safety if i.severity == "blocking"}
        per_task: dict[str, list[ReviewIssue]] = {}
        unowned: list[ReviewIssue] = []
        for issue in blocking:
            owner = owner_of.get(issue.file)
            if owner in done:
                per_task.setdefault(owner, []).append(issue)
            else:
                unowned.append(issue)
        requeued, labels, errors = [], [], []
        for tid, issues in per_task.items():
            if requeue(rc, rc.task(tid), review_failures(issues), carry_patch=False,
                       park=False, park_reason="blocking review issues remain"):
                requeued.append(tid)
            else:
                unowned += issues
        for issue in unowned:
            errors.append(f"unresolved blocking review issue: {issue.category} in "
                          f"{issue.file}: {issue.message}"[:300])
            if _key(issue) in security:
                labels.append("unsafe")
                owner = owner_of.get(issue.file)
                key = rc.task(owner).ticket_key if owner else rc.epic_key
                rc.deps.tickets.mark(key, TicketMarker.unsafe)
        rc.event("review_blocking", requeued=requeued, unresolved=len(unowned))
        return {"next": "fix" if requeued else "preview", "labels": sorted(set(labels)),
                "errors": errors}

    @node
    async def preview(self, rc: RunContext) -> dict:
        """The preview itself (build, start, health check, smoke tests) is part of the
        delivery (M07), so a failed preview is reported, never fatal."""
        rc.event("preview_requested", route=rc.route.value if rc.route else None)
        return {}


__all__ = ["ReviewNodes", "owners"]
