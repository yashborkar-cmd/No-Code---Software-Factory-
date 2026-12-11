"""T06-13: drag and drop priority in To do (AC-M06-05)."""

from __future__ import annotations

import re

from factory.storage.repos import EventLog, TicketRepo

BOARD = "/projects/demo-leave"


def column_keys(html: str) -> dict[str, list[str]]:
    result = {}
    for status, body in re.findall(
            r'<div class="column-body[^"]*" data-status="(\w+)">(.*?)</div>\s*</section>',
            html, re.S):
        result[status] = re.findall(r'<article class="card[^"]*" data-key="([A-Z]+-\d+)"', body)
    return result


def todo_order(client) -> list[str]:
    return column_keys(client.get(BOARD).text)["todo"]


def test_drag_markup_only_on_todo_cards_when_flag_on(make):
    html = make(drag_drop=True).get(BOARD).text
    assert 'data-drag="true"' in html
    draggable = re.findall(r'data-key="(LM-\d+)" data-status="(\w+)"[^>]*draggable="true"', html)
    assert sorted(k for k, _ in draggable) == ["LM-10", "LM-7", "LM-8"]
    assert {s for _, s in draggable} == {"todo"}
    assert 'class="column-body sortable" data-status="todo"' in html
    assert html.count("sortable") == 1                       # no other column is a drop zone


def test_ac_m06_05_reorder_updates_priority_and_board_order(make, conn):
    client = make(drag_drop=True)
    assert todo_order(client) == ["LM-7", "LM-8", "LM-10"]
    r = client.post("/tickets/LM-10/priority", json={"position": 0})
    assert r.status_code == 200
    assert r.json()["order"] == ["LM-10", "LM-7", "LM-8"]
    assert todo_order(client) == ["LM-10", "LM-7", "LM-8"]
    prios = {k: TicketRepo(conn).require(k).priority for k in ("LM-10", "LM-7", "LM-8")}
    assert prios == {"LM-10": 4, "LM-7": 5, "LM-8": 6}
    kinds = [e.kind for e in EventLog(conn).since("demo-leave", 0, 5000)]
    assert kinds.count("updated") >= 3


def test_reorder_to_the_middle_and_the_end_and_form_encoding(make):
    client = make(drag_drop=True)
    assert client.post("/tickets/LM-7/priority", data={"position": "1"}).json()["order"] == \
        ["LM-8", "LM-7", "LM-10"]
    assert client.post("/tickets/LM-8/priority", json={"position": 99}).json()["order"] == \
        ["LM-7", "LM-10", "LM-8"]


def test_ac_m06_05_cross_column_moves_are_impossible(make, conn):
    client = make(drag_drop=True)
    for key in ("LM-6", "LM-5", "LM-4", "LM-2", "LM-1"):     # not in To do (or an epic)
        assert client.post(f"/tickets/{key}/priority", json={"position": 0}).status_code == 409
    before = {t.key: t.status for t in TicketRepo(conn).list("demo-leave")}
    client.post("/tickets/LM-7/priority", json={"position": 0})
    after = {t.key: t.status for t in TicketRepo(conn).list("demo-leave")}
    assert before == after                                    # reordering never changes status
    paths = {r.path for r in client.app.routes if hasattr(r, "methods") and "POST" in r.methods}
    assert not [p for p in paths if "status" in p or "move" in p]


def test_the_priority_change_decides_what_is_claimed_next(make, conn):
    """Ready tasks are claimed by (priority, key) order: after the move LM-10 comes first."""
    make(drag_drop=True).post("/tickets/LM-10/priority", json={"position": 0})
    todo = TicketRepo(conn).list("demo-leave", status="todo")
    assert [t.key for t in todo] == ["LM-10", "LM-7", "LM-8"]


def test_endpoint_is_404_when_the_flag_is_off(client, conn):
    r = client.post("/tickets/LM-7/priority", json={"position": 0})
    assert r.status_code == 404 and "features.drag_drop" in r.text
    assert TicketRepo(conn).require("LM-7").priority == 4
    assert 'draggable="true"' not in client.get(BOARD).text


def test_bad_input(make):
    client = make(drag_drop=True)
    assert client.post("/tickets/LM-7/priority", json={"position": "x"}).status_code == 422
    assert client.post("/tickets/LM-999/priority", json={"position": 0}).status_code == 404


def test_js_never_allows_dropping_outside_to_do(client):
    js = client.get("/static/app.js").text
    assert 'column-body[data-status="todo"]' in js and "initDrag" in js
    assert "/priority" in js
