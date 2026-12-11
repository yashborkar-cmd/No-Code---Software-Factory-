"""Live board updates: one delta function shared by polling and server-sent events.

A delta holds only what changed since an event id: the cards whose tickets had events,
the column counts, and (when anything happened) the epic header and Needs you lane.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from factory.web.deps import Ctx, open_ctx
from factory.web.templating import templates
from factory.web.views_board import BoardView, build_board

CARD_LIMIT = 500


def _macros():
    return templates.env.get_template("components/macros.html").module


def render_partial(name: str, board: BoardView) -> str:
    return templates.env.get_template(name).render(b=board)


def board_delta(ctx: Ctx, project_id: str, after: int | None, epic: str | None = None
                ) -> dict[str, Any] | None:
    """Changes since event `after` (None: a full snapshot of every card). None when the
    project does not exist."""
    if ctx.projects.get(project_id) is None:
        return None
    events = ctx.events.since(project_id, after or 0, CARD_LIMIT) if after is not None else []
    last = events[-1].id if events else (after if after is not None else
                                         ctx.events.latest_id(project_id))
    if after is not None and not events:
        return {"last_event_id": last, "changed": False, "cards": [], "counts": {}}
    board = build_board(ctx, project_id, epic)
    if board is None:
        return None
    if after is None:
        wanted = set(board.cards)
    else:
        wanted = {e.ticket_key for e in events if e.ticket_key} & set(board.cards)
    macros = _macros()
    cards = [{"key": key, "status": board.cards[key].status,
              "priority": board.cards[key].priority, "number": board.cards[key].number,
              "html": str(macros.card(board.cards[key]))}
             for key in sorted(wanted, key=lambda k: board.cards[k].number)]
    return {
        "last_event_id": max(last, board.last_event_id) if after is None else last,
        "changed": True, "cards": cards,
        "counts": {status: len(items) for status, _name, items in board.columns},
        "epic_header": render_partial("partials/epic_header.html", board),
        "needs_you": render_partial("partials/needs_you.html", board),
        "alerts": len(board.alerts), "masked": board.masked_total,
        "masked_title": board.masked_title}


def sse_message(delta: dict[str, Any]) -> str:
    return f"id: {delta['last_event_id']}\nevent: board\ndata: {json.dumps(delta)}\n\n"


async def event_stream(app, user, project_id: str, after: int | None, epic: str | None = None, *,
                       poll_s: float = 0.5, heartbeat_s: float = 15.0,
                       is_disconnected: Callable[[], Awaitable[bool]] | None = None,
                       max_messages: int | None = None) -> AsyncIterator[str]:
    """Stream board deltas as server-sent events.

    Polls the event log every `poll_s`; sends a comment heartbeat every `heartbeat_s` so
    proxies keep the connection open. `after` is the resume point (`Last-Event-ID`);
    None starts at the current end of the log.
    """

    def fetch(cursor: int | None) -> dict[str, Any] | None:
        ctx = open_ctx(app, user)
        try:
            if cursor is None:
                return {"last_event_id": ctx.events.latest_id(project_id), "changed": False}
            return board_delta(ctx, project_id, cursor, epic)
        finally:
            ctx.conn.close()

    cursor = after
    if cursor is None:
        start = await asyncio.to_thread(fetch, None)
        cursor = start["last_event_id"] if start else 0
    yield "retry: 2000\n\n"
    sent, quiet = 0, 0.0
    while max_messages is None or sent < max_messages:
        if is_disconnected is not None and await is_disconnected():
            return
        delta = await asyncio.to_thread(fetch, cursor)
        if delta is None:
            return
        if delta["changed"]:
            cursor = delta["last_event_id"]
            yield sse_message(delta)
            sent, quiet = sent + 1, 0.0
            continue
        await asyncio.sleep(poll_s)
        quiet += poll_s
        if quiet >= heartbeat_s:
            yield ": heartbeat\n\n"
            sent, quiet = sent + 1, 0.0
