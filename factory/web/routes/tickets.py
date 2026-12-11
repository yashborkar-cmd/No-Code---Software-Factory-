"""Ticket detail."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.templating import templates
from factory.web.views_ticket import build_ticket

router = guarded()


@router.get("/tickets/{key}")
def ticket_detail(key: str, request: Request, ctx: Ctx = Depends(get_ctx)):
    view = build_ticket(ctx, key)
    if view is None:
        raise HTTPException(404, f"Unknown ticket {key}")
    return templates.TemplateResponse(request, "ticket.html", {"v": view, "t": view.ticket})
