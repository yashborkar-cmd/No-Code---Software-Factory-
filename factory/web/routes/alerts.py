"""Alert page and answer flow."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from factory.web import safety
from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.services import answer_alert
from factory.web.templating import templates

router = guarded()


def _render(request: Request, ctx: Ctx, alert_id: str, form: dict, errors: dict,
            findings=None, status: int = 200):
    alert = ctx.alerts.get(alert_id)
    if alert is None:
        raise HTTPException(404, f"Unknown alert {alert_id}")
    run = ctx.runs.get(alert.run_id)
    return templates.TemplateResponse(request, "alert.html", {
        "alert": alert, "run": run, "form": form, "errors": errors,
        "findings": findings or [], "warning": safety.warning_message(findings or [])},
        status_code=status)


@router.get("/alerts/{alert_id}")
def alert_page(alert_id: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    return _render(request, ctx, alert_id, {}, {})


@router.post("/alerts/{alert_id}/answer")
async def alert_answer(alert_id: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    form = {k: str(v) for k, v in (await request.form()).items()}
    outcome = answer_alert(ctx, alert_id, form, mask=form.get("mask") == "1")
    if outcome.alert is None:
        raise HTTPException(404, f"Unknown alert {alert_id}")
    if outcome.ok:
        run = ctx.runs.get(outcome.alert.run_id)
        return RedirectResponse(f"/projects/{run.project_id}" if run else "/", status_code=303)
    return _render(request, ctx, alert_id, form, outcome.errors, outcome.findings,
                   status=422 if outcome.errors else 200)
