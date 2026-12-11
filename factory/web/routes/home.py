"""Projects home."""

from __future__ import annotations

from fastapi import Depends, Request

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.templating import templates

router = guarded()


@router.get("/")
def home(request: Request, ctx: Ctx = Depends(get_ctx)):
    return templates.TemplateResponse(request, "home.html", {"projects": []})
