"""T06-15: delivery page actions for branch/PR and write-back (flags github_pr and
local_writeback)."""

from __future__ import annotations

import pytest

from factory.schemas import Delivery, Project, ProjectSource, Run, Ticket, utcnow
from factory.storage.repos import DeliveryRepo, JobQueue, ProjectRepo, RunRepo, TicketRepo

PAGE = "/runs/demo-run-1/delivery"


def finish(conn, labels=(), run_id="demo-run-1", **fields):
    RunRepo(conn).set_status(run_id, "done", finished_at=utcnow())
    DeliveryRepo(conn).save(Delivery(run_id=run_id, preview_url=None, zip_path=None,
                                     report_path="r.md", pass_rate=1.0, labels=list(labels),
                                     branch=fields.get("branch"), pr_url=fields.get("pr_url")))


def make_project(conn, kind, **source):
    ProjectRepo(conn).create(Project(id="p2", key="GH", name="Other", created_at=utcnow(),
                                     source=ProjectSource(kind=kind, **source)))
    TicketRepo(conn).create(Ticket(
        key="GH-1", project_id="p2", epic_key=None, type="epic", title="E", description="E",
        status="todo", ledger_state=None, priority=0, assignee="user", criteria_ids=[], attempts=0,
        tokens_in=0, tokens_out=0, cost_usd=None, markers=[], created_at=utcnow(),
        updated_at=utcnow()))
    RunRepo(conn).create(Run(id="r-p2", project_id="p2", epic_key="GH-1", strategy="parallel",
                             preset="lean", status="done", stop_reason=None,
                             started_at=utcnow(), finished_at=utcnow()))
    finish(conn, run_id="r-p2")


def test_actions_are_hidden_with_all_flags_off(client, conn):
    finish(conn)
    html = client.get(PAGE).text
    assert 'id="push-branch"' not in html and 'id="write-back"' not in html
    assert client.post(PAGE.replace("delivery", "push-branch")).status_code == 404
    assert client.post(PAGE.replace("delivery", "write-back")).status_code == 404
    assert JobQueue(conn).list() == []


def test_push_branch_enqueues_a_job_for_github_projects(make, conn):
    make_project(conn, "github", url="https://github.com/o/r")
    client = make(github_pr=True)
    html = client.get("/runs/r-p2/delivery").text
    assert 'id="push-branch"' in html and "Never the default branch" in html
    r = client.post("/runs/r-p2/push-branch", data={"open_pr": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("?notice=push_branch")
    jobs = JobQueue(conn).list()
    assert [(j.kind.value, j.payload) for j in jobs] == [
        ("push_branch", {"run_id": "r-p2", "open_pr": True})]
    page = client.get(r.headers["location"]).text
    assert "Push requested" in page and "A push is queued." in page
    again = client.post("/runs/r-p2/push-branch", data={"open_pr": "1"})
    assert again.status_code == 409 and "already queued" in again.text
    assert len(JobQueue(conn).list()) == 1


def test_push_is_refused_for_non_github_unfinished_or_unsafe(make, conn):
    client = make(github_pr=True)
    assert client.post("/runs/demo-run-1/push-branch").status_code == 409     # no delivery yet
    finish(conn)
    r = client.post("/runs/demo-run-1/push-branch")
    assert r.status_code == 409 and "imported from GitHub" in r.text
    make_project(conn, "github", url="https://github.com/o/r")
    DeliveryRepo(conn).save(Delivery(run_id="r-p2", preview_url=None, zip_path=None,
                                     report_path="r.md", pass_rate=1.0, labels=["unsafe"],
                                     branch=None, pr_url=None))
    r = client.post("/runs/r-p2/push-branch")
    assert r.status_code == 409 and "unsafe" in r.text
    assert JobQueue(conn).list() == []


def test_pull_request_link_replaces_the_button(make, conn):
    make_project(conn, "github", url="https://github.com/o/r")
    DeliveryRepo(conn).save(Delivery(run_id="r-p2", preview_url=None, zip_path=None,
                                     report_path="r.md", pass_rate=1.0, labels=[],
                                     branch="factory/gh-1", pr_url="https://github.com/o/r/pull/3"))
    html = make(github_pr=True).get("/runs/r-p2/delivery").text
    assert "https://github.com/o/r/pull/3" in html and "Push branch" not in html


def test_write_back_needs_confirmation(make, conn, seeded):
    folder = seeded["allowed"] / "app"
    folder.mkdir()
    make_project(conn, "local", path=str(folder))
    client = make(local_writeback=True)
    assert "I understand this changes files in my original folder." in \
        client.get("/runs/r-p2/delivery").text
    r = client.post("/runs/r-p2/write-back", data={})
    assert r.status_code == 422 and "Tick the confirmation" in r.text
    assert JobQueue(conn).list() == []
    r = client.post("/runs/r-p2/write-back", data={"confirm": "yes"}, follow_redirects=False)
    assert r.status_code == 303
    assert [(j.kind.value, j.payload) for j in JobQueue(conn).list()] == [
        ("write_back", {"run_id": "r-p2", "confirm": True})]
    assert client.post("/runs/r-p2/write-back", data={"confirm": "yes"}).status_code == 409


def test_write_back_rechecks_the_allowed_root(make, conn, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    make_project(conn, "local", path=str(outside))
    r = make(local_writeback=True).post("/runs/r-p2/write-back", data={"confirm": "yes"})
    assert r.status_code == 409 and "allowed roots" in r.text
    assert JobQueue(conn).list() == []


def test_write_back_is_refused_for_github_projects(make, conn):
    make_project(conn, "github", url="https://github.com/o/r")
    r = make(local_writeback=True).post("/runs/r-p2/write-back", data={"confirm": "yes"})
    assert r.status_code == 409 and "local folder" in r.text


@pytest.mark.parametrize("path", ["/runs/demo-run-1/push-branch", "/runs/demo-run-1/write-back"])
def test_unknown_run_404(make, path):
    client = make(github_pr=True, local_writeback=True)
    assert client.post(path.replace("demo-run-1", "nope")).status_code == 404
