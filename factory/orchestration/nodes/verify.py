"""Verify: `merge_queue`, `integrate` (the integration check with the QA tests), `fix`."""

from __future__ import annotations

from factory.agents.qa import QAEngineer
from factory.orchestration.fix_loop import failures_of, passed
from factory.orchestration.merge_queue import MergeQueue, requeue
from factory.orchestration.nodes.build import QA
from factory.orchestration.runtime import RunContext, node
from factory.orchestration.workspaces import read_file, write_file
from factory.sandbox.coverage import apply_criteria
from factory.schemas.reports import TestFailure, TestReport
from factory.schemas.tickets import LedgerState, TicketLink, TicketStatus, TicketType

L = LedgerState


def _add_qa_tests(rc: RunContext) -> list[str]:
    """Write the QA patch set (criteria and contract tests) into `main/`."""
    written = []
    for path, fp in rc.ws.load_patch(QA).files.items():
        if read_file(rc.ws.main, path) != fp.after:
            write_file(rc.ws.main, path, fp.after)
            written.append(path)
    return written


def _resolve_stories(rc: RunContext, report: TestReport) -> None:
    coverage = report.criteria_coverage
    for story in rc.deps.tickets.of_epic(rc.project_id, rc.epic_key, TicketType.story):
        if story.status in (TicketStatus.resolved, TicketStatus.closed):
            continue
        ok = (all(coverage.get(c) == "pass" for c in story.criteria_ids)
              if story.criteria_ids else passed(report))
        if ok:
            rc.deps.tickets.walk(story.key, TicketStatus.resolved,
                                 "all its criteria tests pass after the final merge")
        else:
            rc.deps.tickets.walk(story.key, TicketStatus.in_review, "criteria tests ran")


def _resolve_bugs(rc: RunContext, report: TestReport) -> None:
    failing = {f.fingerprint for f in report.failures}
    for bug in rc.deps.tickets.of_epic(rc.project_id, rc.epic_key, TicketType.bug):
        if bug.status in (TicketStatus.resolved, TicketStatus.closed):
            continue
        fingerprint = next((line.split(":", 1)[1].strip()
                            for line in bug.description.splitlines()
                            if line.startswith("Fingerprint:")), None)
        if fingerprint not in failing:
            rc.deps.tickets.walk(bug.key, TicketStatus.resolved, "its tests pass now")


class VerifyNodes:
    deps: object

    @node
    async def merge_queue(self, rc: RunContext) -> dict:
        queue = MergeQueue(rc)
        await queue.run()
        return {"budget": rc.budget_snapshot()}

    @node
    async def integrate(self, rc: RunContext) -> dict:
        """Full checks on `main/` with the QA tests; failures go to the suspected tasks."""
        plan = rc.plan
        done = rc.ledger.with_state(plan, L.done)
        if not done:
            return {"next": "deliver"}
        _add_qa_tests(rc)
        rc.deps.tickets.walk(rc.epic_key, TicketStatus.in_progress, "integration")
        report = await rc.run_checks(rc.ws.main, rc.full_levels())
        requirements = rc.requirements
        tests_ran = any(lv in ("contract", "acceptance") for lv in rc.full_levels())
        if requirements and requirements.criteria and tests_ran:
            report = apply_criteria(report, [c.id for c in requirements.criteria])
        rounds = (rc.state.get("integration_rounds") or 0) + 1
        patch = {"test_report": report, "integration_rounds": rounds}
        _resolve_stories(rc, report)
        _resolve_bugs(rc, report)
        if passed(report):
            return {**patch, "next": "review"}
        blamed = self._blame(rc, report)
        requeued = [tid for tid, failures in blamed.items()
                    if requeue(rc, rc.task(tid), failures, carry_patch=False, park=False,
                               park_reason="integration tests still failing")]
        rc.event("integration_failed", failed=report.failed, requeued=requeued)
        return {**patch, "next": "fix" if requeued else "review"}

    @staticmethod
    def _blame(rc: RunContext, report: TestReport) -> dict[str, list[TestFailure]]:
        """One bug ticket per failure fingerprint (QA drafts); each failure goes to its
        suspected task, else to the last merged task."""
        plan = rc.plan
        done = {t.id for t in rc.ledger.with_state(plan, L.done)}
        merged = [m["task_id"] for m in rc.ws.merge_log()["merges"] if m["task_id"] in done]
        fallback = merged[-1] if merged else None
        by_fp = {f.fingerprint: f for f in failures_of(report)}
        blamed: dict[str, list[TestFailure]] = {}
        for draft in QAEngineer.report(report, plan) or []:
            draft = draft.model_copy(update={
                "description": f"{draft.description}\nFingerprint: {draft.fingerprint}"})
            bug = rc.deps.tickets.create_bug(rc.project_id, rc.epic_key, draft)
            owner = draft.suspected_task_id if draft.suspected_task_id in done else fallback
            if owner is None:
                continue
            rc.deps.tickets.link(TicketLink(from_key=bug.key, to_key=rc.task(owner).ticket_key,
                                            kind="caused_by"))
            failure = by_fp.get(draft.fingerprint)
            if failure is not None:
                blamed.setdefault(owner, []).append(failure)
        if not blamed and fallback is not None:
            blamed[fallback] = failures_of(report)
        return blamed

    @node
    async def fix(self, rc: RunContext) -> dict:
        """Blamed tasks are queued for the fix loop; `dispatch` sends them to a worker."""
        queued = [t.id for t in rc.ledger.with_state(rc.plan, L.retry_queued)]
        rc.event("fix_round", tasks=queued)
        return {}


__all__ = ["VerifyNodes"]
