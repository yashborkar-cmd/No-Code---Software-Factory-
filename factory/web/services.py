"""Write actions of the web app. They only create rows the spec lets the web app create
(projects, epic tickets, runs) and enqueue jobs; the worker does everything else.

Free text goes through `factory.core.redaction` before it is stored; the raw text is
never written to the database, the event log or the logs.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from factory.core.errors import ContractError
from factory.core.ids import is_project_key, new_id, suggest_project_key
from factory.core.paths import is_allowed_source
from factory.core.redaction import redact
from factory.schemas.alerts import Alert, AlertKind
from factory.schemas.common import BudgetPreset, Strategy, utcnow
from factory.schemas.project import Project, ProjectSource
from factory.schemas.runs import JobKind, Run
from factory.schemas.security import SecretFinding
from factory.schemas.tickets import Ticket, TicketMarker
from factory.storage.db import transaction
from factory.web.deps import Ctx

GITHUB_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?(?:\.git)?/?$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
log = logging.getLogger(__name__)
SOURCE_KINDS = ("github", "local", "new")


def valid_branch(name: str) -> bool:
    return bool(BRANCH_RE.match(name)) and ".." not in name and not name.endswith(("/", ".lock"))


@dataclass
class ProjectOutcome:
    project: Project | None = None
    errors: dict[str, str] = field(default_factory=dict)
    job_id: str | None = None


def add_project(ctx: Ctx, data: Mapping[str, str | None]) -> ProjectOutcome:
    """Validate the Add project form, create the project and enqueue its `onboard` job.
    On invalid input nothing is created and `errors` maps each field to its message."""
    get = lambda name: (data.get(name) or "").strip()  # noqa: E731
    errors: dict[str, str] = {}
    name, kind = get("name"), get("source_kind") or "new"
    if not name:
        errors["name"] = "Give the project a name."
    elif len(name) > 80:
        errors["name"] = "The name can be at most 80 characters."
    key = get("key").upper() or (suggest_project_key(name) if name else "")
    if key and not is_project_key(key):
        errors["key"] = "The key is 2 to 5 capital letters (for example LM)."
    elif key and ctx.projects.get_by_key(key) is not None:
        errors["key"] = f"The key {key} is already used by another project."
    url = branch = path = None
    if kind not in SOURCE_KINDS:
        errors["source_kind"] = "Choose GitHub, local folder or new project."
    elif kind == "github":
        url, branch = get("url"), get("branch") or None
        if not GITHUB_RE.match(url):
            errors["url"] = "Enter a GitHub repository URL such as https://github.com/owner/repo."
        if branch is not None and not valid_branch(branch):
            errors["branch"] = "That is not a valid branch name."
    elif kind == "local":
        path = get("path")
        if not path:
            errors["path"] = "Enter the folder to copy."
        elif not _allowed_local(ctx, path):
            errors["path"] = ("This folder is outside the allowed roots (FACTORY_ALLOWED_ROOTS) "
                              "or does not exist.")
    if errors:
        return ProjectOutcome(errors=errors)
    project = Project(id=new_id(), key=key, name=name, created_at=utcnow(),
                      source=ProjectSource(kind=kind, url=url, branch=branch, path=path))
    try:
        with transaction(ctx.conn, immediate=True):
            ctx.projects.create(project)
            job = ctx.jobs.enqueue(JobKind.onboard, {"project_id": project.id})
    except ContractError:
        return ProjectOutcome(errors={"key": f"The key {key} is already used by another project."})
    return ProjectOutcome(project=project, job_id=job.id)


def _allowed_local(ctx: Ctx, path: str) -> bool:
    try:
        return is_allowed_source(Path(path), ctx.settings.allowed_roots)
    except (OSError, ValueError):
        return False


# ---- epics ---------------------------------------------------------------------------

@dataclass
class EpicOutcome:
    epic: Ticket | None = None
    run: Run | None = None
    job_id: str | None = None
    findings: list[SecretFinding] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    needs_confirmation: bool = False        # secrets found and not yet confirmed

    @property
    def ok(self) -> bool:
        return self.epic is not None


MAX_REQUEST_CHARS = 8000


def create_epic(ctx: Ctx, project_id: str, data: Mapping[str, str | None], *,
                mask: bool) -> EpicOutcome:
    """Validate the Create epic form, store the redacted request as an epic ticket, create
    the run and enqueue `run_epic`. With secrets in the text and `mask` false, nothing is
    created: the caller shows the warning and asks the user to confirm masking."""
    get = lambda name: (data.get(name) or "").strip()  # noqa: E731
    out = EpicOutcome()
    text = (data.get("request") or "").strip()
    preset, strategy, branch = get("preset") or "balanced", get("strategy") or "parallel", \
        get("branch_name")
    if ctx.projects.get(project_id) is None:
        out.errors["project"] = "Unknown project."
    if not text:
        out.errors["request"] = "Describe what you want built."
    elif len(text) > MAX_REQUEST_CHARS:
        out.errors["request"] = f"The request can be at most {MAX_REQUEST_CHARS} characters."
    if preset not in BudgetPreset.__members__:
        out.errors["preset"] = "Choose Lean, Balanced or Thorough."
    if strategy not in Strategy.__members__:
        out.errors["strategy"] = "Choose sequential, adaptive or parallel."
    if branch and not valid_branch(branch):
        out.errors["branch_name"] = "That is not a valid branch name."
    if out.errors:
        return out
    redacted = redact(text, "request", policy=ctx.policy.redaction)
    out.findings = redacted.findings
    if redacted.findings and not mask:
        out.needs_confirmation = True
        return out
    body = redacted.text
    title = body.splitlines()[0].strip()
    title = title if len(title) <= 80 else title[:79].rstrip() + "\u2026"
    now = utcnow()
    with transaction(ctx.conn, immediate=True):
        key = ctx.tickets.next_key(project_id)
        out.epic = ctx.tickets.create(Ticket(
            key=key, project_id=project_id, epic_key=None, type="epic", title=title,
            description=body, status="todo", ledger_state=None, priority=0, assignee="user",
            criteria_ids=[], attempts=0, tokens_in=0, tokens_out=0, cost_usd=None, markers=[],
            created_at=now, updated_at=now), actor=ctx.user.id)
        out.run = ctx.runs.create(Run(
            id=new_id(), project_id=project_id, epic_key=key, strategy=strategy, preset=preset,
            status="queued", stop_reason=None, started_at=now, finished_at=None))
        for finding in redacted.findings:
            ctx.events.append(project_id, key, "redaction",
                              {"kind": finding.kind.value, "placeholder": finding.placeholder,
                               "location": "request", "run_id": out.run.id}, ctx.user.id)
        payload = {"run_id": out.run.id}
        if branch:
            payload["branch_name"] = branch
        out.job_id = ctx.jobs.enqueue(JobKind.run_epic, payload).id
    log.info("epic created", extra={"run_id": out.run.id, "ticket_key": key,
                                    "fields": {"secrets_masked": len(redacted.findings)}})
    return out


# ---- alerts --------------------------------------------------------------------------

@dataclass
class AnswerOutcome:
    alert: Alert | None = None
    findings: list[SecretFinding] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    needs_confirmation: bool = False
    job_id: str | None = None

    @property
    def ok(self) -> bool:
        return self.alert is not None and not self.errors and not self.needs_confirmation


def _tickets_of(alert: Alert) -> list[str]:
    return [alert.ticket_key] if alert.ticket_key else []


def answer_alert(ctx: Ctx, alert_id: str, data: Mapping[str, str | None], *,
                 mask: bool) -> AnswerOutcome:
    """Answer an open alert: close it, record the answer and enqueue the resume job.

    An alert with options takes one of them (plus an optional free-text note, kept as a
    comment). An alert without options takes free text as the answer. Free text is
    redacted before it is stored or sent on; the raw text is never kept.
    """
    out = AnswerOutcome(alert=ctx.alerts.get(alert_id))
    alert = out.alert
    if alert is None:
        out.errors["alert"] = "Unknown alert."
        return out
    if alert.status != "open":
        out.errors["alert"] = f"This alert is already {alert.status}."
        return out
    answer = (data.get("answer") or "").strip()
    note = (data.get("note") or "").strip()
    if alert.options:
        if answer not in alert.options:
            out.errors["answer"] = "Choose one of the options."
    elif not answer:
        out.errors["answer"] = "Type your answer."
    if len(answer) > MAX_REQUEST_CHARS or len(note) > MAX_REQUEST_CHARS:
        out.errors["note"] = f"At most {MAX_REQUEST_CHARS} characters."
    if out.errors:
        return out
    free_text = {} if alert.options else {"answer": answer}
    if note:
        free_text["note"] = note
    cleaned: dict[str, str] = {}
    mapping: dict[str, str] = {}
    for name, text in free_text.items():
        result = redact(text, "request", policy=ctx.policy.redaction, mapping=mapping)
        cleaned[name] = result.text
        out.findings += result.findings
    if out.findings and not mask:
        out.needs_confirmation = True
        return out
    final = answer if alert.options else cleaned["answer"]
    run = ctx.runs.get(alert.run_id)
    project_id = run.project_id if run else None
    with transaction(ctx.conn, immediate=True):
        out.alert = ctx.alerts.answer(alert.id, final)
        if project_id:
            for finding in out.findings:
                ctx.events.append(project_id, alert.ticket_key, "redaction", {
                    "kind": finding.kind.value, "placeholder": finding.placeholder,
                    "location": "request", "run_id": alert.run_id}, ctx.user.id)
            ctx.events.append(project_id, run.epic_key, "alert_answered", {
                "alert_id": alert.id, "kind": alert.kind.value, "run_id": alert.run_id,
                "answer": final}, ctx.user.id)
        for key in _tickets_of(alert):
            if not any(key in _tickets_of(a) for a in ctx.alerts.list_open()):
                ctx.tickets.mark(key, TicketMarker.escalated, on=False, actor=ctx.user.id)
        if cleaned.get("note") and alert.ticket_key:
            ctx.tickets.comment(alert.ticket_key, ctx.user.id,
                                f"Answer note for alert {alert.id}: {cleaned['note']}")
        if alert.kind != AlertKind.low_pass_rate:      # alert 10 is a notification only
            job = ctx.jobs.enqueue(JobKind.resume, {"run_id": alert.run_id,
                                                    "alert_id": alert.id, "answer": final})
            out.job_id = job.id
    return out


def resume_run(ctx: Ctx, run_id: str) -> AnswerOutcome:
    """Retry a run paused by alert 4: answer its open provider-failure alert with `retry`."""
    run = ctx.runs.get(run_id)
    out = AnswerOutcome()
    if run is None:
        out.errors["run"] = "Unknown run."
        return out
    pending = [a for a in ctx.alerts.list_open(run_id)
               if a.kind == AlertKind.provider_failure]
    if not pending:
        out.errors["run"] = "This run is not paused by a provider failure."
        return out
    return answer_alert(ctx, pending[0].id, {"answer": "retry"}, mask=True)


# ---- priority (drag and drop within To do) -------------------------------------------

class PriorityError(ValueError):
    """The move is not allowed; `status` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


def reorder_priority(ctx: Ctx, key: str, position: int) -> dict[str, int]:
    """Move a To do ticket to `position` (0-based) among the To do tickets of its epic and
    renumber their priorities. Only priority changes: status stays with the orchestrator."""
    ticket = ctx.tickets.get(key)
    if ticket is None:
        raise PriorityError(f"Unknown ticket {key}", 404)
    if ticket.type.value == "epic" or ticket.status.value != "todo":
        raise PriorityError("Only tickets in To do can be reordered; status is owned by the "
                            "orchestrator.", 409)
    column = [t for t in ctx.tickets.list(ticket.project_id, status="todo",
                                          epic_key=ticket.epic_key)
              if t.type.value != "epic"]
    others = [t for t in column if t.key != key]
    others.insert(max(0, min(position, len(others))), ticket)
    base = min(t.priority for t in column)
    result: dict[str, int] = {}
    with transaction(ctx.conn, immediate=True):
        for offset, item in enumerate(others):
            result[item.key] = base + offset
            if item.priority != base + offset:
                ctx.tickets.update(item.key, actor=ctx.user.id, priority=base + offset)
    return result


# ---- outward delivery actions (opt-in, behind feature flags) -------------------------

FINISHED_RUNS = ("done", "partial")


class ActionError(ValueError):
    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


def _deliverable(ctx: Ctx, run_id: str):
    run = ctx.runs.get(run_id)
    if run is None:
        raise ActionError(f"Unknown run {run_id}", 404)
    delivery = ctx.deliveries.get(run_id)
    if delivery is None or run.status.value not in FINISHED_RUNS:
        raise ActionError("The run has no finished delivery yet.")
    if any(lb.value == "unsafe" for lb in delivery.labels):
        raise ActionError("This delivery is labelled unsafe: nothing is pushed or written back "
                          "until the flagged secrets are resolved.")
    project = ctx.projects.get(run.project_id)
    assert project is not None
    return run, delivery, project


def _already(ctx: Ctx, kind: str, run_id: str) -> bool:
    return any(j.kind.value == kind and j.status in ("queued", "running")
               and j.payload.get("run_id") == run_id for j in ctx.jobs.list())


def request_push_branch(ctx: Ctx, run_id: str, *, open_pr: bool) -> str:
    """Enqueue `push_branch` for a GitHub project (flag `features.github_pr`)."""
    if not ctx.features.github_pr:
        raise ActionError("Pushing a branch is turned off (features.github_pr).", 404)
    _run, delivery, project = _deliverable(ctx, run_id)
    if project.source.kind.value != "github":
        raise ActionError("Only projects imported from GitHub can push a branch.")
    if delivery.branch and (delivery.pr_url or not open_pr):
        raise ActionError("A branch has already been pushed for this run.")
    if _already(ctx, "push_branch", run_id):
        raise ActionError("A push is already queued for this run.")
    return ctx.jobs.enqueue(JobKind.push_branch, {"run_id": run_id, "open_pr": open_pr}).id


def request_write_back(ctx: Ctx, run_id: str, *, confirmed: bool) -> str:
    """Enqueue `write_back` to the original local folder (flag `features.local_writeback`).
    Needs an explicit confirmation and re-checks that the folder is still an allowed root."""
    if not ctx.features.local_writeback:
        raise ActionError("Write-back is turned off (features.local_writeback).", 404)
    _run, _delivery, project = _deliverable(ctx, run_id)
    if project.source.kind.value != "local" or not project.source.path:
        raise ActionError("Only projects imported from a local folder can be written back.")
    if not confirmed:
        raise ActionError("Tick the confirmation to write the result back to your folder.", 422)
    if not _allowed_local(ctx, project.source.path):
        raise ActionError("The source folder is no longer inside the allowed roots.")
    if _already(ctx, "write_back", run_id):
        raise ActionError("A write-back is already queued for this run.")
    return ctx.jobs.enqueue(JobKind.write_back, {"run_id": run_id, "confirm": True}).id
