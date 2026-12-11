"""Project board page."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from factory.web.deps import Ctx, get_ctx
from factory.web.live import board_delta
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


@router.get("/projects/{project_id}/board")
def board_delta_json(project_id: str, after: int | None = None, epic: str | None = None,
                     ctx: Ctx = Depends(get_ctx)):
    """Polling endpoint: only the cards that changed since event `after` (every card when
    `after` is omitted)."""
    delta = board_delta(ctx, project_id, after, epic)
    if delta is None:
        raise HTTPException(404, f"Unknown project {project_id}")
    return JSONResponse(delta, headers={"Cache-Control": "no-store"})
