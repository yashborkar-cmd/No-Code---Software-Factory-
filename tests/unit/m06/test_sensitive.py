"""T06-06a: sensitive-data warning, /scan, redacted storage, "secrets masked" badge
(AC-M06-11)."""

from __future__ import annotations

import logging
import re

from factory.storage.repos import JobQueue, TicketRepo

POST = "/projects/demo-leave/epics"
API_KEY = "sk-live-AbCdEf0123456789xYzQrStUv"
CONN_PW = "Sup3rS3cretPw99"
CONNECTION = f"postgresql://leave_app:{CONN_PW}@db.internal:5432/leave"
REQUEST = f"Build leave export. Use key {API_KEY} and database {CONNECTION} for the sync job."


def everything_on_disk(env) -> bytes:
    data = b""
    for path in env["data"].rglob("*"):
        if path.is_file():
            data += path.read_bytes()
    return data


def test_scan_endpoint_returns_warning_fragment_with_both_kinds(client):
    r = client.post("/scan", data={"text": REQUEST})
    assert r.status_code == 200
    assert 'data-kinds="api_key,connection_string"' in r.text
    assert "an API key" in r.text and "a database connection string" in r.text
    assert "Edit request" in r.text and "Continue with masking" in r.text
    assert API_KEY not in r.text and CONN_PW not in r.text


def test_scan_endpoint_is_empty_for_clean_text(client):
    r = client.post("/scan", data={"text": "Add a calendar page. Use os.environ['TOKEN']."})
    assert r.status_code == 200 and "Sensitive data" not in r.text


def test_scan_runs_on_the_server_with_the_shared_rules(client, monkeypatch):
    import factory.web.safety as safety

    seen = []
    original = safety.scan
    monkeypatch.setattr(safety, "scan", lambda *a, **k: seen.append(a[0]) or original(*a, **k))
    client.post("/scan", data={"text": REQUEST})
    assert seen == [REQUEST]


def test_submit_with_secrets_warns_and_stores_nothing(client, conn):
    r = client.post(POST, data={"request": REQUEST})
    assert r.status_code == 200
    assert "Sensitive data found" in r.text and 'name="mask"' in r.text
    assert TicketRepo(conn).get("LM-11") is None
    assert JobQueue(conn).list() == []


def test_ac_m06_11_masked_epic_never_stores_raw_values(client, conn, seeded, caplog):
    caplog.set_level(logging.DEBUG)
    r = client.post(POST, data={"request": REQUEST, "mask": "1"}, follow_redirects=False)
    assert r.status_code == 303
    epic = TicketRepo(conn).require("LM-11")
    assert "[REDACTED:api_key_1]" in epic.description
    assert "[REDACTED:" in epic.description and API_KEY not in epic.description
    assert CONN_PW not in epic.description
    events = conn.execute("SELECT data FROM ticket_events").fetchall()
    assert any(e[0] == "redaction" for e in conn.execute("SELECT kind FROM ticket_events"))
    assert not any(API_KEY in e[0] or CONN_PW in e[0] for e in events)
    conn.execute("PRAGMA wal_checkpoint(FULL)")
    blob = everything_on_disk(seeded)
    assert API_KEY.encode() not in blob and CONN_PW.encode() not in blob
    assert API_KEY not in caplog.text and CONN_PW not in caplog.text
    job = next(j for j in JobQueue(conn).list() if j.kind.value == "run_epic")
    assert API_KEY not in str(job.payload)
    board = client.get("/projects/demo-leave").text
    assert "2 secrets masked" in board
    assert re.search(r'title="api_key: 1, connection_string: 1"', board)
    assert API_KEY not in board and CONN_PW not in board


def test_clean_text_needs_no_confirmation(client, conn):
    r = client.post(POST, data={"request": "Add a calendar"}, follow_redirects=False)
    assert r.status_code == 303
    assert "secrets masked" not in client.get("/projects/demo-leave").text


def test_warning_is_not_an_alert(client, conn):
    from factory.storage.repos import AlertRepo

    client.post(POST, data={"request": REQUEST})
    assert len(AlertRepo(conn).list()) == 1            # only the seeded one


def test_js_wires_debounced_scan(client):
    js = client.get("/static/app.js").text
    assert "'/scan'" in js and "500" in js
