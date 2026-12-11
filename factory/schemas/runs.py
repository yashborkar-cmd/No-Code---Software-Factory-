"""Runs, background jobs and deliveries."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime

from factory.schemas.common import BudgetPreset, Strategy, StrictModel


class RunStatus(StrEnum):
    queued = "queued"
    running = "running"
    waiting_human = "waiting_human"
    done = "done"
    partial = "partial"
    failed = "failed"


class Run(StrictModel):
    id: str
    project_id: str
    epic_key: str
    strategy: Strategy
    preset: BudgetPreset
    status: RunStatus
    stop_reason: str | None
    started_at: AwareDatetime
    finished_at: AwareDatetime | None


class JobKind(StrEnum):
    onboard = "onboard"
    run_epic = "run_epic"
    resume = "resume"
    preview = "preview"
    cleanup = "cleanup"
    push_branch = "push_branch"    # added for M06/M07: payload {run_id, open_pr}
    write_back = "write_back"      # added for M06/M07: payload {run_id, confirm: true}


class Job(StrictModel):
    id: str
    kind: JobKind
    payload: dict
    status: Literal["queued", "running", "done", "failed"]
    attempts: int
    locked_by: str | None
    created_at: AwareDatetime
    updated_at: AwareDatetime


class DeliveryLabel(StrEnum):
    needs_review = "needs_review"
    unsafe = "unsafe"
    partial = "partial"
    unverified = "unverified"


class Delivery(StrictModel):
    run_id: str
    preview_url: str | None
    zip_path: str | None
    report_path: str
    pass_rate: float | None
    labels: list[DeliveryLabel]
    branch: str | None
    pr_url: str | None
