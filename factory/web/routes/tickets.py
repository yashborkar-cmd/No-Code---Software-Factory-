"""Ticket detail."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.services import PriorityError, reorder_priority
from factory.web.templating import templates
from factory.web.views_ticket import build_ticket

router = guarded()


@router.get("/tickets/{key}")
def ticket_detail(key: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    view = build_ticket(ctx, key)
    if view is None:
        raise HTTPException(404, f"Unknown ticket {key}")
    return templates.TemplateResponse(request, "ticket.html", {"v": view, "t": view.ticket})


@router.post("/tickets/{key}/priority")
async def ticket_priority(key: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    """Reorder a To do card (flag `features.drag_drop`). Body: `{"position": 0}` as JSON or
    a form field."""
    if not ctx.features.drag_drop:
        raise HTTPException(404, "Drag and drop is turned off (features.drag_drop).")
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await request.json()
    else:
        body = dict(await request.form())
    try:
        position = int(body.get("position"))
    except (TypeError, ValueError, AttributeError):
        raise HTTPException(422, "position must be a whole number") from None
    try:
        order = reorder_priority(ctx, key, position)
    except PriorityError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return JSONResponse({"order": list(order), "priorities": order})
