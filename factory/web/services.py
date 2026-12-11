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
from factory.schemas.common import BudgetPreset, Strategy, utcnow
from factory.schemas.project import Project, ProjectSource
from factory.schemas.runs import JobKind, Run
from factory.schemas.security import SecretFinding
from factory.schemas.tickets import Ticket
from factory.storage.db import transaction
from factory.web.deps import Ctx

GITHUB_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?(?:\.git)?/?$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
log = logging.getLogger(__name__)
SOURCE_KINDS = ("github", "local", "new")


def valid_branch(name: str) -> bool:
    return bool(BRANCH_RE.match(name)) and ".." not in name and not name.endswith(("/", ".lock"))


def add_project(ctx: Ctx, data: Mapping[str, str | None]) -> tuple[Project | None, dict[str, str]]:
    """Validate the Add project form, create the project and enqueue its `onboard` job.
    Returns the project, or None with `{field: message}` errors."""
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
        return None, errors
    project = Project(id=new_id(), key=key, name=name, created_at=utcnow(),
                      source=ProjectSource(kind=kind, url=url, branch=branch, path=path))
    try:
        with transaction(ctx.conn, immediate=True):
            ctx.projects.create(project)
            ctx.jobs.enqueue(JobKind.onboard, {"project_id": project.id})
    except ContractError:
        return None, {"key": f"The key {key} is already used by another project."}
    return project, {}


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
        ctx.jobs.enqueue(JobKind.run_epic, payload)
    log.info("epic created", extra={"run_id": out.run.id, "ticket_key": key,
                                    "fields": {"secrets_masked": len(redacted.findings)}})
    return out
