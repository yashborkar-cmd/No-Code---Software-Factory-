"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from factory.core.policy import PolicyStore
from factory.core.settings import Settings, get_settings
from factory.storage.migrate import open_database
from factory.web.templating import WEB_DIR, templates

log = logging.getLogger(__name__)


def create_app(db_path: Path | str | None = None, policy_path: Path | str | None = None,
               settings: Settings | None = None) -> FastAPI:
    """Build the app. Defaults come from settings: the database at `FACTORY_DATA_DIR` and
    the policy at `<FACTORY_CONFIG_DIR>/policy.yaml`."""
    settings = settings or get_settings()
    db_path = Path(db_path) if db_path is not None else settings.db_path
    policy_path = (Path(policy_path) if policy_path is not None
                   else settings.factory_config_dir / "policy.yaml")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        open_database(db_path).close()          # apply pending migrations
        yield

    app = FastAPI(title="AI Software Factory", lifespan=lifespan)
    app.state.settings = settings
    app.state.db_path = db_path
    app.state.policy_store = PolicyStore(policy_path)
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    from factory.web.routes import register

    register(app)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api/") or request.url.path in ("/scan",):
            from fastapi.exception_handlers import http_exception_handler

            return await http_exception_handler(request, exc)
        return HTMLResponse(
            templates.get_template("error.html").render(
                request=request, status=exc.status_code, message=str(exc.detail)),
            status_code=exc.status_code)

    return app
