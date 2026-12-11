"""View model for the projects home page."""

from __future__ import annotations

from dataclasses import dataclass

from factory.schemas.project import Project
from factory.web.deps import Ctx
from factory.web.usage_view import UsageSummary, summarize


@dataclass
class ProjectRow:
    project: Project
    source_label: str
    language: str
    mode: str
    last_run_status: str
    last_run_id: str | None
    usage: UsageSummary
    onboarding: str          # "", "queued", "running", "failed"


def source_label(project: Project) -> str:
    src = project.source
    if src.kind == "github":
        return f"GitHub {src.url or ''}" + (f" @ {src.branch}" if src.branch else "")
    if src.kind == "local":
        return f"Local {src.path}"
    return "New project"


def onboarding_state(ctx: Ctx, project_id: str) -> str:
    """The state of the project's latest `onboard` job ("" when none is pending)."""
    for job in reversed(ctx.jobs.list()):
        if job.kind.value == "onboard" and job.payload.get("project_id") == project_id:
            return {"queued": "queued", "running": "running", "failed": "failed"}.get(
                job.status, "")
    return ""


def project_rows(ctx: Ctx) -> list[ProjectRow]:
    rows = []
    for project in ctx.projects.list():
        runs = ctx.runs.list_for_project(project.id)
        records = [r for run in runs for r in ctx.usage.for_run(run.id)]
        profile = ctx.projects.get_profile(project.id)
        last = runs[-1] if runs else None
        rows.append(ProjectRow(
            project=project, source_label=source_label(project),
            language=profile.language.value if profile else "not onboarded",
            mode=profile.mode.value if profile else "n/a",
            last_run_status=last.status.value if last else "no runs",
            last_run_id=last.id if last else None, usage=summarize(records),
            onboarding=onboarding_state(ctx, project.id)))
    return rows
