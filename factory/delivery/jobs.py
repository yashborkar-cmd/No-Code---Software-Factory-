"""Worker entry point for the delivery page's opt-in actions.

M06 enqueues `JobKind.push_branch` (payload `{run_id, open_pr}`) and `JobKind.write_back`
(payload `{run_id, confirm: true}`). The worker calls `handle_job(job, deps)` for them; any
other kind is not ours and returns False. Failures raise `DeliveryError` after the reason
was recorded as a `delivery.action_failed` event, so the worker marks the job failed.
"""

from __future__ import annotations

from factory.delivery import github
from factory.delivery.actions import push_branch_for_run, write_back_for_run
from factory.orchestration.deps import Deps
from factory.schemas.runs import Job, JobKind

DELIVERY_KINDS = (JobKind.push_branch, JobKind.write_back)


def handle_job(job: Job, deps: Deps, *, cfg: github.GithubConfig | None = None) -> bool:
    """Run a delivery job. True when the job was one of ours (and succeeded)."""
    payload = job.payload
    if job.kind == JobKind.push_branch:
        push_branch_for_run(deps, payload["run_id"], open_pr=bool(payload.get("open_pr")),
                            cfg=cfg)
        return True
    if job.kind == JobKind.write_back:
        write_back_for_run(deps, payload["run_id"], confirm=payload.get("confirm") is True)
        return True
    return False


__all__ = ["DELIVERY_KINDS", "handle_job"]
