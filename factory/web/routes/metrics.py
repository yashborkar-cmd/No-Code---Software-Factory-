"""Metrics pages."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.templating import templates
from factory.web.views_metrics import build_metrics

router = guarded()


@router.get("/metrics")
def metrics(request: Request, ctx: Ctx = Depends(get_ctx)):
    return templates.TemplateResponse(request, "metrics.html", {"m": build_metrics(ctx)})


@router.get("/runs/{run_id}/metrics")
def run_metrics(run_id: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    view = build_metrics(ctx, run_id)
    if view is None:
        raise HTTPException(404, f"Unknown run {run_id}")
    return templates.TemplateResponse(request, "metrics.html", {"m": view})
