"""Project board page."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded
from factory.web.templating import templates
from factory.web.views_board import build_board

router = guarded()


@router.get("/projects/{project_id}")
def board(project_id: str, request: Request, epic: str | None = None,
          ctx: Ctx = Depends(get_ctx)):
    view = build_board(ctx, project_id, epic)
    if view is None:
        raise HTTPException(404, f"Unknown project {project_id}")
    return templates.TemplateResponse(request, "board.html", {"b": view})
