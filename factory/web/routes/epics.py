"""Create epic form and the sensitive-data check used by its inline warning."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from factory.web import safety
from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.services import create_epic
from factory.web.templating import templates

router = guarded()

PRESET_NOTES = {"lean": "Fastest and cheapest. One retry per task, no LLM review.",
                "balanced": "The default. Two retries per task.",
                "thorough": "Most checks, stronger model tier, LLM review."}


def _render(request: Request, ctx: Ctx, project_id: str, form: dict, errors: dict,
            findings=None, status: int = 200):
    project = ctx.projects.get(project_id)
    if project is None:
        raise HTTPException(404, f"Unknown project {project_id}")
    budgets = {name: getattr(ctx.policy.budgets, name) for name in PRESET_NOTES}
    return templates.TemplateResponse(request, "epic_new.html", {
        "project": project, "form": form, "errors": errors, "presets": PRESET_NOTES,
        "budgets": budgets, "findings": findings or [],
        "warning": safety.warning_message(findings or [])}, status_code=status)


@router.get("/projects/{project_id}/epics/new")
def epic_form(project_id: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    return _render(request, ctx, project_id, {"preset": "balanced", "strategy": "parallel"}, {})


@router.post("/projects/{project_id}/epics")
async def epic_create(project_id: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    form = {k: str(v) for k, v in (await request.form()).items()}
    outcome = create_epic(ctx, project_id, form, mask=form.get("mask") == "1")
    if outcome.ok:
        return RedirectResponse(f"/projects/{project_id}", status_code=303)
    return _render(request, ctx, project_id, form, outcome.errors, outcome.findings, status=422
                   if outcome.errors else 200)


@router.post("/scan")
async def scan_fragment(request: Request, ctx: Ctx = Depends(get_ctx)):
    """HTML fragment for the inline warning (empty when the text is clean)."""
    form = await request.form()
    findings = safety.scan_text(str(form.get("text", "")), ctx.policy)
    return templates.TemplateResponse(request, "partials/scan_warning.html", {
        "findings": findings, "warning": safety.warning_message(findings)})
