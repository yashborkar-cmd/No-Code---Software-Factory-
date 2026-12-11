"""T06-06: Create epic form (AC-M06-02)."""

from __future__ import annotations

from factory.storage.repos import JobQueue, RunRepo, TicketRepo

NEW = "/projects/demo-leave/epics/new"
POST = "/projects/demo-leave/epics"


def test_form_renders_with_presets_and_default_strategy(client):
    html = client.get(NEW).text
    for text in ("Lean", "Balanced", "Thorough", "Parallel (default)", "Branch name"):
        assert text in html
    assert 'value="parallel" selected' in html


def test_ac_m06_02_create_epic_creates_ticket_run_and_job(client, conn):
    r = client.post(POST, data={"request": "Add a team calendar page\nwith public holidays",
                                "preset": "lean", "strategy": "adaptive",
                                "branch_name": "factory/calendar"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/projects/demo-leave"
    epic = TicketRepo(conn).require("LM-11")
    assert epic.type.value == "epic" and epic.status.value == "todo"
    assert epic.title == "Add a team calendar page"
    assert epic.description == "Add a team calendar page\nwith public holidays"
    assert epic.assignee == "user"
    runs = [x for x in RunRepo(conn).list_for_project("demo-leave") if x.epic_key == "LM-11"]
    assert len(runs) == 1
    run = runs[0]
    assert (run.strategy.value, run.preset.value, run.status.value) == ("adaptive", "lean",
                                                                         "queued")
    jobs = [j for j in JobQueue(conn).list() if j.kind.value == "run_epic"]
    assert [j.payload for j in jobs] == [{"run_id": run.id, "branch_name": "factory/calendar"}]


def test_defaults_are_balanced_and_parallel_without_branch(client, conn):
    client.post(POST, data={"request": "Fix overlapping leave"}, follow_redirects=False)
    run = next(x for x in RunRepo(conn).list_for_project("demo-leave")
               if x.epic_key == "LM-11")
    assert (run.strategy.value, run.preset.value) == ("parallel", "balanced")
    job = next(j for j in JobQueue(conn).list() if j.kind.value == "run_epic")
    assert job.payload == {"run_id": run.id}


def test_new_epic_appears_on_the_board_header(client):
    client.post(POST, data={"request": "Brand new epic title"})
    assert "Brand new epic title" in client.get("/projects/demo-leave").text


def test_ac_m06_02_invalid_input_shows_inline_errors(client, conn):
    r = client.post(POST, data={"request": "  ", "preset": "huge", "strategy": "fast",
                                "branch_name": "bad branch name"})
    assert r.status_code == 422
    for msg in ("Describe what you want built.", "Choose Lean, Balanced or Thorough.",
                "Choose sequential, adaptive or parallel.", "not a valid branch name"):
        assert msg in r.text
    assert TicketRepo(conn).get("LM-11") is None
    assert JobQueue(conn).list() == []


def test_request_length_limit(client):
    r = client.post(POST, data={"request": "x" * 8001})
    assert r.status_code == 422 and "at most 8000" in r.text


def test_unknown_project_is_404(client):
    assert client.get("/projects/nope/epics/new").status_code == 404
    assert client.post("/projects/nope/epics", data={"request": "x"}).status_code == 404
