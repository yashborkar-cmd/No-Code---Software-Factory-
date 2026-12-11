"""Delivery page and file downloads."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.services import ActionError, request_push_branch, request_write_back
from factory.web.templating import templates
from factory.web.views_delivery import build_delivery, safe_file

router = guarded()

NOTICES = {"push_branch": "Push requested. The worker pushes the branch and opens the pull "
                          "request; this page shows the links when it is done.",
           "write_back": "Write-back requested. The worker applies it to your folder on a new "
                         "branch or with backups; nothing is overwritten without them."}


@router.get("/runs/{run_id}/delivery")
def delivery_page(run_id: str, request: Request, notice: str | None = None,
                  ctx: Ctx = Depends(get_ctx)):
    view = build_delivery(ctx, run_id)
    if view is None:
        raise HTTPException(404, f"Unknown run {run_id}")
    return templates.TemplateResponse(request, "delivery.html", {
        "v": view, "notice": NOTICES.get(notice or ""), "error": None})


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


def _action_page(request: Request, ctx: Ctx, run_id: str, message: str, status: int):
    view = build_delivery(ctx, run_id)
    return templates.TemplateResponse(request, "delivery.html", {
        "v": view, "notice": None, "error": message}, status_code=status)


@router.post("/runs/{run_id}/push-branch")
async def push_branch(run_id: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    form = await request.form()
    try:
        request_push_branch(ctx, run_id, open_pr=form.get("open_pr") == "1")
    except ActionError as exc:
        if exc.status == 404:
            raise HTTPException(404, str(exc)) from None
        return _action_page(request, ctx, run_id, str(exc), exc.status)
    return RedirectResponse(f"/runs/{run_id}/delivery?notice=push_branch", status_code=303)


@router.post("/runs/{run_id}/write-back")
async def write_back(run_id: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    form = await request.form()
    try:
        request_write_back(ctx, run_id, confirmed=form.get("confirm") == "yes")
    except ActionError as exc:
        if exc.status == 404:
            raise HTTPException(404, str(exc)) from None
        return _action_page(request, ctx, run_id, str(exc), exc.status)
    return RedirectResponse(f"/runs/{run_id}/delivery?notice=write_back", status_code=303)
