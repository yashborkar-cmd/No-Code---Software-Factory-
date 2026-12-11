"""Delivery page and file downloads."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.templating import templates
from factory.web.views_delivery import build_delivery, safe_file

router = guarded()


@router.get("/runs/{run_id}/delivery")
def delivery_page(run_id: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    view = build_delivery(ctx, run_id)
    if view is None:
        raise HTTPException(404, f"Unknown run {run_id}")
    return templates.TemplateResponse(request, "delivery.html", {"v": view})


@router.get("/runs/{run_id}/download/{kind}")
def download(run_id: str, kind: str, ctx: Ctx = Depends(get_ctx)):
    delivery = ctx.deliveries.get(run_id)
    if delivery is None or kind not in ("zip", "report"):
        raise HTTPException(404, "No such download")
    path = safe_file(ctx, delivery.zip_path if kind == "zip" else delivery.report_path)
    if path is None:
        raise HTTPException(404, "The file is not available")
    media = "application/zip" if kind == "zip" else "text/markdown; charset=utf-8"
    return FileResponse(path, media_type=media, filename=path.name)
