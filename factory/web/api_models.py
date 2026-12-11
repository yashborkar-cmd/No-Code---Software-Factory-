"""Request and response shapes of the JSON API (`/api/v1`). Responses reuse the shared
schemas from `factory.schemas`; unknown cost and token counts are `null`, never 0."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from factory.core.policy import BudgetLimits
from factory.schemas.alerts import Alert
from factory.schemas.project import Project
from factory.schemas.runs import Delivery, Run
from factory.schemas.security import SecretFinding
from factory.schemas.tickets import Ticket


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddProjectRequest(Request):
    name: str
    key: str | None = None
    source_kind: str = "new"
    url: str | None = None
    branch: str | None = None
    path: str | None = None


class CreateEpicRequest(Request):
    request: str
    preset: str = "balanced"
    strategy: str = "parallel"
    branch_name: str | None = None


class AnswerRequest(Request):
    answer: str | None = None
    note: str | None = None


class ScanRequest(Request):
    text: str


class StateResponse(BaseModel):
    running_runs: list[Run]
    open_alerts: list[Alert]
    queue_length: int
    running_jobs: int
    previews: int
    sandboxes: int | None = None     # only the sandbox broker talks to Docker; unknown here


class ProfileSummary(BaseModel):
    fingerprint: str
    language: str
    framework: str | None
    package_manager: str | None
    test_command: str | None
    start_command: str | None
    file_count: int
    mode: str
    database_engine: str | None
    baseline_passed: int | None
    baseline_failed: int | None


class ProjectResponse(BaseModel):
    project: Project
    profile: ProfileSummary | None
    tickets: list[Ticket]


class BudgetSnapshot(BaseModel):
    preset: str
    limits: BudgetLimits
    calls_used: int
    tokens_used: int | None          # None when some call has no token count
    tokens_known: int                # tokens counted so far (a lower bound when unknown)
    seconds_used: float


class Totals(BaseModel):
    calls: int
    cache_hits: int
    errors: int
    input_tokens: int | None
    output_tokens: int | None
    token_sources: list[str]
    cost_usd: float | None
    unknown_cost_calls: int


class RunResponse(BaseModel):
    run: Run
    budget: BudgetSnapshot
    totals: Totals
    delivery: Delivery | None


class MaskedFindings(BaseModel):
    secrets_masked: int
    findings: list[SecretFinding]


class ProjectCreated(BaseModel):
    project: Project
    job_id: str


class EpicCreated(MaskedFindings):
    epic: Ticket
    run: Run
    job_id: str


class AlertAnswered(MaskedFindings):
    alert: Alert
    job_id: str | None


class ResumeResponse(BaseModel):
    alert_id: str
    job_id: str | None


class ScanResponse(BaseModel):
    found: bool
    kinds: list[str]
    message: str
    findings: list[dict[str, Any]]
