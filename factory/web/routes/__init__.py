"""Route modules. `register` mounts them on the app; each router carries the auth
dependency, so adding real auth touches `factory/web/auth.py` only."""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI

from factory.web.auth import current_user


def guarded() -> APIRouter:
    return APIRouter(dependencies=[Depends(current_user)])


def register(app: FastAPI) -> None:
    from factory.web.routes import (
        alerts,
        api,
        board,
        compare,
        delivery,
        epics,
        events,
        home,
        metrics,
        tickets,
    )

    for module in (home, board, events, epics, alerts, delivery, metrics, compare, tickets,
                   api):
        app.include_router(module.router)
