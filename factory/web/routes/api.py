"""JSON API under /api/v1. Same rules as the pages: reads storage, enqueues jobs."""

from __future__ import annotations

from fastapi import Depends, HTTPException
from fastapi.responses import JSONResponse

from factory.schemas.runs import RunStatus
from factory.web import api_models as m
from factory.web import safety
from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.services import add_project, answer_alert, create_epic, resume_run
from factory.web.usage_view import summarize
from factory.web.views_metrics import run_duration

router = guarded()


def _errors(errors: dict[str, str], status: int = 422) -> JSONResponse:
    return JSONResponse({"errors": errors}, status_code=status)


@router.get("/api/v1/state", response_model=m.StateResponse)
def state(ctx: Ctx = Depends(get_ctx)) -> m.StateResponse:
    jobs = ctx.jobs.list()
    return m.StateResponse(
        running_runs=ctx.runs.list_by_status(RunStatus.running, RunStatus.waiting_human),
        open_alerts=ctx.alerts.list_open(),
        queue_length=sum(1 for j in jobs if j.status == "queued"),
        running_jobs=sum(1 for j in jobs if j.status == "running"),
        previews=len(ctx.previews.running()), sandboxes=None)


@router.get("/api/v1/projects/{project_id}", response_model=m.ProjectResponse)
def project(project_id: str, ctx: Ctx = Depends(get_ctx)) -> m.ProjectResponse:
    found = ctx.projects.get(project_id)
    if found is None:
        raise HTTPException(404, f"Unknown project {project_id}")
    profile = ctx.projects.get_profile(project_id)
    summary = None
    if profile is not None:
        baseline = profile.baseline
        summary = m.ProfileSummary(
            fingerprint=profile.fingerprint, language=profile.language.value,
            framework=profile.framework, package_manager=profile.package_manager,
            test_command=profile.test_command, start_command=profile.start_command,
            file_count=profile.file_count, mode=profile.mode.value,
            database_engine=profile.database.engine if profile.database else None,
            baseline_passed=len(baseline.passed) if baseline else None,
            baseline_failed=len(baseline.failed) if baseline else None)
    return m.ProjectResponse(project=found, profile=summary,
                             tickets=ctx.tickets.list(project_id))


@router.get("/api/v1/runs/{run_id}", response_model=m.RunResponse)
def run(run_id: str, ctx: Ctx = Depends(get_ctx)) -> m.RunResponse:
    found = ctx.runs.get(run_id)
    if found is None:
        raise HTTPException(404, f"Unknown run {run_id}")
    records = ctx.usage.for_run(run_id)
    s = summarize(records)
    return m.RunResponse(
        run=found,
        budget=m.BudgetSnapshot(
            preset=found.preset.value, limits=ctx.policy.budgets.for_preset(found.preset),
            calls_used=s.calls - s.cache_hits, tokens_used=s.tokens_total,
            tokens_known=s.tokens_known, seconds_used=run_duration(found)),
        totals=m.Totals(
            calls=s.calls, cache_hits=s.cache_hits, errors=s.errors, input_tokens=s.tokens_in,
            output_tokens=s.tokens_out, token_sources=s.sources, cost_usd=s.cost,
            unknown_cost_calls=s.unknown_cost_calls),
        delivery=ctx.deliveries.get(run_id))


@router.post("/api/v1/projects", response_model=m.ProjectCreated, status_code=201)
def create_project(body: m.AddProjectRequest, ctx: Ctx = Depends(get_ctx)):
    outcome = add_project(ctx, body.model_dump())
    if outcome.project is None:
        return _errors(outcome.errors)
    return m.ProjectCreated(project=outcome.project, job_id=outcome.job_id or "")


@router.post("/api/v1/projects/{project_id}/epics", response_model=m.EpicCreated,
             status_code=201)
def create_project_epic(project_id: str, body: m.CreateEpicRequest,
                        ctx: Ctx = Depends(get_ctx)):
    if ctx.projects.get(project_id) is None:
        raise HTTPException(404, f"Unknown project {project_id}")
    # no interactive step over the API: secrets are always masked, and reported back
    outcome = create_epic(ctx, project_id, body.model_dump(), mask=True)
    if not outcome.ok:
        return _errors(outcome.errors)
    return m.EpicCreated(epic=outcome.epic, run=outcome.run, job_id=outcome.job_id or "",
                         secrets_masked=len(outcome.findings), findings=outcome.findings)


@router.post("/api/v1/alerts/{alert_id}/answer", response_model=m.AlertAnswered)
def answer(alert_id: str, body: m.AnswerRequest, ctx: Ctx = Depends(get_ctx)):
    if ctx.alerts.get(alert_id) is None:
        raise HTTPException(404, f"Unknown alert {alert_id}")
    outcome = answer_alert(ctx, alert_id, body.model_dump(), mask=True)
    if not outcome.ok:
        return _errors(outcome.errors, 409 if "alert" in outcome.errors else 422)
    return m.AlertAnswered(alert=outcome.alert, job_id=outcome.job_id,
                           secrets_masked=len(outcome.findings), findings=outcome.findings)


@router.post("/api/v1/runs/{run_id}/resume", response_model=m.ResumeResponse)
def resume(run_id: str, ctx: Ctx = Depends(get_ctx)):
    if ctx.runs.get(run_id) is None:
        raise HTTPException(404, f"Unknown run {run_id}")
    outcome = resume_run(ctx, run_id)
    if not outcome.ok:
        return _errors(outcome.errors, 409)
    return m.ResumeResponse(alert_id=outcome.alert.id, job_id=outcome.job_id)


@router.post("/api/v1/scan", response_model=m.ScanResponse)
def scan(body: m.ScanRequest, ctx: Ctx = Depends(get_ctx)) -> dict:
    return safety.scan_payload(safety.scan_text(body.text, ctx.policy))
