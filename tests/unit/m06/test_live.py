"""T06-11 and T06-12: polling partial updates and the SSE stream (AC-M06-04)."""

from __future__ import annotations

import asyncio
import json
import re

import pytest

from factory.storage.repos import EventLog, TicketRepo
from factory.web.auth import DEMO_USER
from factory.web.live import board_delta, event_stream

BOARD = "/projects/demo-leave"


def last_event(html: str) -> int:
    return int(re.search(r'data-last-event="(\d+)"', html).group(1))


def test_board_declares_polling_when_sse_is_off(client):
    html = client.get(BOARD).text
    assert 'data-live="poll"' in html and last_event(html) > 0
    js = client.get("/static/app.js").text
    assert "setInterval(poll, 2000)" in js


def test_ac_m06_04_event_appears_via_polling(client, conn):
    after = last_event(client.get(BOARD).text)
    delta = client.get(f"{BOARD}/board?after={after}").json()
    assert delta["changed"] is False and delta["cards"] == []
    TicketRepo(conn).move("LM-7", "in_progress", "claimed", actor="orchestrator")
    delta = client.get(f"{BOARD}/board?after={after}").json()
    assert delta["changed"] and delta["last_event_id"] > after
    assert [c["key"] for c in delta["cards"]] == ["LM-7"]          # only the changed card
    card = delta["cards"][0]
    assert card["status"] == "in_progress" and 'data-key="LM-7"' in card["html"]
    assert delta["counts"]["in_progress"] == 3 and delta["counts"]["todo"] == 2
    assert "epic-header" not in delta["epic_header"] and "LM-1" in delta["epic_header"]
    again = client.get(f"{BOARD}/board?after={delta['last_event_id']}").json()
    assert again["changed"] is False


def test_polling_without_after_returns_every_card(client):
    delta = client.get(f"{BOARD}/board").json()
    assert [c["key"] for c in delta["cards"]] == [f"LM-{n}" for n in range(2, 11)]
    assert delta["last_event_id"] > 0


def test_a_new_alert_updates_the_needs_you_lane(client, conn):
    after = last_event(client.get(BOARD).text)
    client.post("/alerts/demo-alert-1/answer", data={"answer": "include_reason"})
    delta = client.get(f"{BOARD}/board?after={after}").json()
    assert delta["alerts"] == 0 and "Alert 7" not in delta["needs_you"]


def test_polling_unknown_project_404(client):
    assert client.get("/projects/nope/board?after=1").status_code == 404


# ---- SSE -----------------------------------------------------------------------------------

def test_sse_route_is_404_when_the_flag_is_off(client):
    r = client.get(f"{BOARD}/events")
    assert r.status_code == 404 and "polls instead" in r.text


def test_board_declares_sse_when_the_flag_is_on(make):
    html = make(sse=True).get(BOARD).text
    assert 'data-live="sse"' in html
    assert "EventSource" in make(sse=True).get("/static/app.js").text


def parse(message: str) -> dict:
    fields = dict(line.split(": ", 1) for line in message.strip().splitlines())
    return {"id": int(fields["id"]), "event": fields["event"], "data": json.loads(fields["data"])}


async def collect(app, after, n, epic=None, **kw):
    out = []
    async for chunk in event_stream(app, DEMO_USER, "demo-leave", after, epic, poll_s=0.05, **kw):
        if chunk.startswith("id:"):
            out.append(parse(chunk))
        if len(out) >= n:
            break
    return out


@pytest.mark.asyncio
async def test_ac_m06_04_event_appears_via_sse_within_two_seconds(make, conn):
    app = make(sse=True).app
    after = EventLog(conn).latest_id("demo-leave")
    task = asyncio.create_task(collect(app, after, 1))
    await asyncio.sleep(0.2)
    TicketRepo(conn).move("LM-7", "in_progress", "claimed")
    messages = await asyncio.wait_for(task, timeout=2)
    assert messages[0]["event"] == "board" and messages[0]["id"] > after
    assert [c["key"] for c in messages[0]["data"]["cards"]] == ["LM-7"]
    assert messages[0]["data"]["cards"][0]["status"] == "in_progress"


@pytest.mark.asyncio
async def test_sse_resumes_from_last_event_id_without_gaps_or_repeats(make, conn):
    app = make(sse=True).app
    log, tickets = EventLog(conn), TicketRepo(conn)
    start = log.latest_id("demo-leave")
    tickets.move("LM-7", "in_progress", "a")
    first = (await asyncio.wait_for(collect(app, start, 1), 2))[0]
    tickets.move("LM-8", "in_progress", "b")           # arrives while "disconnected"
    second = (await asyncio.wait_for(collect(app, first["id"], 1), 2))[0]
    assert [c["key"] for c in second["data"]["cards"]] == ["LM-8"]
    assert second["id"] > first["id"]


@pytest.mark.asyncio
async def test_sse_starts_at_the_end_of_the_log_without_a_resume_point(make, conn):
    app = make(sse=True).app
    chunks = []
    stream = event_stream(app, DEMO_USER, "demo-leave", None, poll_s=0.05, heartbeat_s=0.2,
                          max_messages=1)
    async for chunk in stream:
        chunks.append(chunk)
    assert chunks[0].startswith("retry:")
    assert chunks[1:] == [": heartbeat\n\n"]           # nothing replayed, only a heartbeat


def test_sse_route_streams_with_headers_and_last_event_id(make, conn):
    client = make(sse=True)
    client.app.state.sse_max_messages = 1
    after = EventLog(conn).latest_id("demo-leave")
    TicketRepo(conn).move("LM-7", "in_progress", "x")
    r = client.get(f"{BOARD}/events", headers={"Last-Event-ID": str(after)})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache"
    assert "event: board" in r.text and f"id: {after + 1}" in r.text
    assert client.get("/projects/nope/events").status_code == 404


def test_delta_function_returns_none_for_unknown_project(conn):
    from factory.core.policy import load_policy  # noqa: F401
    from factory.web.deps import Ctx

    ctx = Ctx(conn=conn, settings=None, policy=None, user=DEMO_USER)
    assert board_delta(ctx, "nope", 0) is None
