"""JSON API under /api/v1."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from factory.web.deps import Ctx, get_ctx
from factory.web.routes import guarded

router = guarded()


@router.get("/api/v1/state")
def state(ctx: Ctx = Depends(get_ctx)) -> dict:
    return {}
