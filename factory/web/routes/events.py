"""Server-sent events for the board (flag `features.sse`)."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from factory.web.auth import User, current_user
from factory.web.deps import open_ctx
from factory.web.live import event_stream
from factory.web.routes import guarded

router = guarded()


@router.get("/projects/{project_id}/events")
async def project_events(project_id: str, request: Request, after: int | None = None,
                         epic: str | None = None, user: User = Depends(current_user)):
    app = request.app
    if not app.state.policy_store.get().features.sse:
        raise HTTPException(404, "Live updates over SSE are turned off (features.sse); "
                                 "the board polls instead.")
    header = request.headers.get("last-event-id", "")
    resume = int(header) if header.isdigit() else after
    ctx = open_ctx(app, user)
    try:
        if ctx.projects.get(project_id) is None:
            raise HTTPException(404, f"Unknown project {project_id}")
    finally:
        ctx.conn.close()
    stream = event_stream(app, user, project_id, resume, epic,
                          is_disconnected=request.is_disconnected,
                          max_messages=getattr(app.state, "sse_max_messages", None))
    return StreamingResponse(stream, media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})

