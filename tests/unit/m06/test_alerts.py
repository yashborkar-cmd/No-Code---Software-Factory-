"""T06-07: alert page and answer flow (AC-M06-06), including the sensitive-data check on
the answer box (AC-M06-11)."""

from __future__ import annotations

import re

from factory.schemas import Alert, utcnow
from factory.storage.repos import AlertRepo, EventLog, JobQueue, RunRepo, TicketRepo

ALERT = "/alerts/demo-alert-1"
KEY = "sk-live-AbCdEf0123456789xYzQrStUv"


def test_alert_page_shows_question_evidence_options_default_countdown(client):
    html = client.get(ALERT).text
    assert "may contain medical details" in html
    assert "personal health data" in html
    assert 'value="exclude_reason" checked' in html and "(default)" in html
    assert "include_reason" in html
    assert 'data-deadline="' in html and "in 1" in html      # about 15 minutes left
    assert "Alert 7" in html


def test_ac_m06_06_answer_enqueues_resume_and_leaves_needs_you_lane(client, conn):
    assert "/alerts/demo-alert-1" in client.get("/projects/demo-leave").text
    r = client.post(ALERT + "/answer", data={"answer": "include_reason"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/projects/demo-leave"
    alert = AlertRepo(conn).get("demo-alert-1")
    assert (alert.status, alert.answer) == ("answered", "include_reason")
    jobs = [j for j in JobQueue(conn).list() if j.kind.value == "resume"]
    assert [j.payload for j in jobs] == [{"run_id": "demo-run-1", "alert_id": "demo-alert-1",
                                          "answer": "include_reason"}]
    board = client.get("/projects/demo-leave").text
    assert 'class="panel lane hidden" id="needs-you"' in board
    assert "/alerts/demo-alert-1" not in board.split('id="board"')[0]
    assert "Alert 7" not in board
    kinds = [e.kind for e in EventLog(conn).since("demo-leave", 0, 5000)]
    assert "alert_answered" in kinds


def test_answer_clears_the_escalated_marker_when_no_other_alert_is_open(client, conn):
    assert "escalated" in [m.value for m in TicketRepo(conn).require("LM-10").markers]
    client.post(ALERT + "/answer", data={"answer": "exclude_reason"})
    assert "escalated" not in [m.value for m in TicketRepo(conn).require("LM-10").markers]


def test_invalid_option_is_an_inline_error_and_changes_nothing(client, conn):
    r = client.post(ALERT + "/answer", data={"answer": "delete_everything"})
    assert r.status_code == 422 and "Choose one of the options." in r.text
    assert AlertRepo(conn).get("demo-alert-1").status == "open"
    assert JobQueue(conn).list() == []


def test_answered_alert_cannot_be_answered_twice(client, conn):
    client.post(ALERT + "/answer", data={"answer": "include_reason"})
    r = client.post(ALERT + "/answer", data={"answer": "exclude_reason"})
    assert r.status_code == 422 and "already answered" in r.text
    assert len(JobQueue(conn).list()) == 1
    assert "include_reason" in client.get(ALERT).text and "Your answer" not in client.get(ALERT).text


def test_unknown_alert_is_404(client):
    assert client.get("/alerts/nope").status_code == 404
    assert client.post("/alerts/nope/answer", data={"answer": "x"}).status_code == 404


def test_free_text_answer_with_secret_warns_then_stores_masked(client, conn):
    AlertRepo(conn).create(Alert(
        id="free-1", run_id="demo-run-1", ticket_key="LM-10", kind="high_impact_ambiguity",
        severity="P1", question="Which SMTP server?", evidence="unknown", options=[],
        default_option="none", deadline=utcnow().replace(year=2099), status="open",
        answer=None))
    text = f"use smtp://mailer:Sup3rS3cretPw99@smtp.internal:587 with key {KEY}"
    r = client.post("/alerts/free-1/answer", data={"answer": text})
    assert r.status_code == 200 and "Sensitive data found" in r.text
    assert AlertRepo(conn).get("free-1").status == "open"
    r = client.post("/alerts/free-1/answer", data={"answer": text, "mask": "1"},
                    follow_redirects=False)
    assert r.status_code == 303
    stored = AlertRepo(conn).get("free-1").answer
    assert "[REDACTED:" in stored and KEY not in stored and "Sup3rS3cretPw99" not in stored
    job = [j for j in JobQueue(conn).list() if j.payload.get("alert_id") == "free-1"][0]
    assert KEY not in str(job.payload) and "Sup3rS3cretPw99" not in str(job.payload)
    assert "secrets masked" in client.get("/projects/demo-leave").text


def test_note_with_secret_is_masked_in_the_ticket_comment(client, conn):
    r = client.post(ALERT + "/answer", data={"answer": "exclude_reason", "note": f"FYI {KEY}"})
    assert "Sensitive data found" in r.text
    client.post(ALERT + "/answer", data={"answer": "exclude_reason", "note": f"FYI {KEY}",
                                         "mask": "1"})
    comments = [c.body for c in TicketRepo(conn).comments("LM-10")]
    assert any("[REDACTED:api_key_1]" in c for c in comments)
    assert not any(KEY in c for c in comments)


def test_low_pass_rate_alert_closes_without_a_resume_job(client, conn):
    AlertRepo(conn).create(Alert(
        id="a10", run_id="demo-run-1", ticket_key=None, kind="low_pass_rate", severity="P2",
        question="Pass rate 50%", evidence="e", options=["accept", "needs_review"],
        default_option="needs_review", deadline=utcnow().replace(year=2099), status="open",
        answer=None))
    r = client.post("/alerts/a10/answer", data={"answer": "accept"}, follow_redirects=False)
    assert r.status_code == 303
    assert JobQueue(conn).list() == []
    assert RunRepo(conn).get("demo-run-1") is not None


def test_answer_page_after_answer_shows_answer(client):
    client.post(ALERT + "/answer", data={"answer": "exclude_reason"})
    html = client.get(ALERT).text
    assert re.search(r"Answered", html) and "exclude_reason" in html
