"""Broker HTTP service around `LocalSandbox`.

`POST /checks`, `POST /previews`, `DELETE /previews/{id}`, `POST /smoke`, `GET /health`.
It accepts only profile ids from `config/languages/` and workspaces under the workspaces
root, and never runs a command string supplied by the caller.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from factory.core.errors import (
    ConfigError,
    PathViolation,
    SandboxError,
    SandboxUnavailable,
    SandboxViolation,
)
from factory.core.interfaces import PreviewHandle
from factory.core.paths import check_id, safe_join
from factory.sandbox.service.models import ChecksRequest, PreviewRequest, SmokeRequest
from factory.schemas import utcnow
from factory.schemas.project import LanguageId, ProjectProfile
from factory.schemas.reports import TestReport

ERRORS: list[tuple[type[Exception], int, str]] = [
    (SandboxViolation, 409, "violation"),
    (SandboxUnavailable, 503, "unavailable"),
    (PathViolation, 400, "path"),
    (ConfigError, 400, "profile"),
    (SandboxError, 500, "sandbox"),
]


def stub_profile(project_id: str, language: str) -> ProjectProfile:
    """The minimal ProjectProfile LocalSandbox needs. Only `language` and `project_id`
    matter: commands always come from the registry profile."""
    return ProjectProfile(
        project_id=project_id, fingerprint="broker", language=LanguageId(language),
        framework=None, package_manager=None, install_command=None, build_command=None,
        test_command=None, start_command=None, entry_points=[], file_count=0, outline="",
        symbol_index_path="", database=None, baseline=None, mode="full", created_at=utcnow())


def create_app(sandbox: Any, workspaces_root: Path, reaper: Any | None = None) -> FastAPI:
    """`sandbox` is a LocalSandbox (or anything with its methods and a `registry`).
    `reaper` (a `factory.sandbox.reaper.Reaper`) enables `POST /reap`: the reaper service
    calls it every minute, so it needs no Docker socket of its own."""
    root = Path(workspaces_root).resolve()
    app = FastAPI(title="factory sandbox broker", docs_url=None, redoc_url=None)

    for error_type, status, kind in ERRORS:
        def handler(request: Request, exc: Exception, status: int = status,
                    kind: str = kind) -> JSONResponse:
            return JSONResponse({"error": kind, "detail": str(exc)}, status_code=status)
        app.add_exception_handler(error_type, handler)

    def workload(body: Any) -> tuple[Path, ProjectProfile]:
        if not sandbox.registry.has(body.language) or body.language not in set(LanguageId):
            raise ConfigError(f"unknown or disabled language profile: {body.language!r}")
        relative = body.workspace
        candidate = Path(relative)
        if candidate.is_absolute():
            try:
                relative = candidate.resolve().relative_to(root).as_posix()
            except ValueError as exc:
                raise PathViolation("workspace is outside the workspaces root") from exc
        workspace = safe_join(root, relative)
        if not workspace.is_dir():
            raise PathViolation("workspace not found under the workspaces root")
        return workspace, stub_profile(body.project_id, body.language)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "docker": sandbox.docker_available(),
                "languages": sandbox.registry.ids()}

    @app.post("/checks", response_model=TestReport)
    def checks(body: ChecksRequest) -> TestReport:
        workspace, profile = workload(body)
        return sandbox.run_checks(workspace, profile, body.levels, body.test_ids,
                                  criteria_ids=body.criteria_ids, run_id=body.run_id,
                                  ticket_key=body.ticket_key)

    @app.post("/previews", response_model=PreviewHandle)
    def start_preview(body: PreviewRequest) -> PreviewHandle:
        workspace, profile = workload(body)
        return sandbox.start_preview(workspace, profile, body.run_id)

    @app.delete("/previews/{preview_id}", status_code=204)
    def stop_preview(preview_id: str) -> Response:
        sandbox.stop_preview(check_id(preview_id, "preview id"))
        return Response(status_code=204)

    @app.post("/reap")
    def reap() -> dict:
        if reaper is None:
            return JSONResponse({"error": "sandbox", "detail": "reaper not configured"},
                                status_code=501)
        return {k: list(v) for k, v in vars(reaper.reap()).items()}

    @app.post("/smoke", response_model=TestReport)
    def smoke(body: SmokeRequest) -> TestReport:
        return sandbox.run_smoke(body.handle, body.endpoints)

    return app


def _build_reaper(sandbox: Any, root: Path) -> Any | None:  # pragma: no cover - wiring
    """The reaper pass the reaper service triggers; it needs the run states (database)."""
    try:
        from factory.sandbox.reaper import Reaper, run_state_from_db

        return Reaper(sandbox.broker, sandbox._preview_manager(), run_state_from_db(),
                      workspaces_root=root,
                      grace_s=sandbox.policy.timeouts.sandbox_total_s + 60)
    except Exception:
        return None


def serve(argv: list[str] | None = None) -> None:  # pragma: no cover - process entry point
    import uvicorn

    from factory.core.logging import setup_logging
    from factory.core.settings import get_settings
    from factory.sandbox.local import LocalSandbox

    parser = argparse.ArgumentParser(prog="python -m factory.sandbox.broker")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    setup_logging()
    root = get_settings().factory_workspaces_dir
    sandbox = LocalSandbox(workspaces_root=root)
    uvicorn.run(create_app(sandbox, root, _build_reaper(sandbox, root)), host=args.host,
                port=args.port)
