"""T06-04: board with columns, cards, markers, epic header and Needs you lane."""

from __future__ import annotations

import re

from factory.core.ids import new_id
from factory.schemas import Project, ProjectSource, utcnow
from factory.storage.repos import JobQueue, ProjectRepo

BOARD = "/projects/demo-leave"


def column_keys(html: str) -> dict[str, list[str]]:
    result = {}
    for status, body in re.findall(
            r'<div class="column-body[^"]*" data-status="(\w+)">(.*?)</div>\s*</section>',
            html, re.S):
        result[status] = re.findall(r'<article class="card[^"]*" data-key="([A-Z]+-\d+)"', body)
    return result


def test_board_groups_tickets_into_the_five_columns(client):
    html = client.get(BOARD).text
    cols = column_keys(html)
    assert sorted(cols["todo"]) == ["LM-10", "LM-7", "LM-8"]
    assert sorted(cols["in_progress"]) == ["LM-6", "LM-9"]
    assert cols["in_review"] == ["LM-5"] and cols["closed"] == ["LM-4"]
    assert sorted(cols["resolved"]) == ["LM-2", "LM-3"]
    shown = [key for keys in cols.values() for key in keys]
    assert "LM-1" not in shown                            # the epic is the header, not a card
    for name in ("To do", "In progress", "In review", "Resolved", "Closed"):
        assert name in html


def test_todo_column_is_ordered_by_priority(client):
    todo = column_keys(client.get(BOARD).text)["todo"]
    assert todo == ["LM-7", "LM-8", "LM-10"]              # priorities 4, 5, 6


def test_cards_show_markers_type_badges_attempts_and_assignee(client):
    html = client.get(BOARD).text
    card8 = re.search(r'data-key="LM-8".*?</article>', html, re.S).group(0)
    assert "Blocked" in card8
    card10 = re.search(r'data-key="LM-10".*?</article>', html, re.S).group(0)
    assert "Parked" in card10 and "Escalated" in card10 and "2" in card10
    assert "badge-violet" in re.search(r'data-key="LM-2".*?</article>', html, re.S).group(0)
    assert "badge-red" in re.search(r'data-key="LM-9".*?</article>', html, re.S).group(0)
    assert "badge-aqua" in re.search(r'data-key="LM-3".*?</article>', html, re.S).group(0)
    assert "developer" in card8


def test_estimated_tokens_get_a_badge_on_the_card(client):
    card5 = re.search(r'data-key="LM-5".*?</article>', client.get(BOARD).text, re.S).group(0)
    assert "est." in card5


def test_epic_header_shows_progress_and_run_status(client):
    html = client.get(BOARD).text
    assert "LM-1" in html and "Leave management: request, approve" in html
    assert "33%" in html                                   # 3 of 9 resolved or closed
    assert "Waiting human" in html and "adaptive" in html


def test_needs_you_lane_lists_open_alert(client):
    html = client.get(BOARD).text
    assert 'id="needs-you"' in html
    assert "Alert 7" in html and "/alerts/demo-alert-1" in html
    assert 'class="panel lane hidden" id="needs-you"' not in html


def test_onboarding_progress_shows_while_the_job_is_pending(client, conn):
    ProjectRepo(conn).create(Project(id="p2", key="NW", name="New one",
                                     source=ProjectSource(kind="new"), created_at=utcnow()))
    JobQueue(conn).enqueue("onboard", {"project_id": "p2"})
    html = client.get("/projects/p2").text
    assert "Onboarding is queued" in html
    assert "No epic yet" in html


def test_unknown_project_is_404(client):
    assert client.get("/projects/" + new_id()).status_code == 404


def test_board_has_no_drag_markup_when_flag_off(client):
    html = client.get(BOARD).text
    assert 'draggable="true"' not in html and 'data-drag="false"' in html


def test_ac_m06_10_layout_is_responsive(client):
    html = client.get(BOARD).text
    assert 'name="viewport"' in html
    css = client.get("/static/app.css").text
    assert "@media (max-width: 760px)" in css
    assert re.search(r"max-width: 760px\).*?\.board \{ grid-template-columns: minmax\(0, 1fr\)",
                     css, re.S)
    assert "overflow-wrap" in css                           # long titles never widen a card
    assert re.search(r"\.board \{[^}]*repeat\(5, minmax\(0, 1fr\)\)", css)
