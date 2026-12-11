"""Health check used by previews and monitoring."""

from __future__ import annotations

from fastapi import APIRouter

from app.models import Health

router = APIRouter(tags=["health"])


@router.get("/health", response_model=Health)
def health() -> Health:
    return Health(status="ok")
