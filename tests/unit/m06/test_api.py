"""T06-10: JSON API (AC-M06-09)."""

from __future__ import annotations

from factory.schemas import Alert, Delivery, Project, Run, Ticket, utcnow
from factory.storage.repos import AlertRepo, JobQueue, RunRepo

KEY = "sk-live-AbCdEf0123456789xYzQrStUv"


def test_ac_m06_09_state(client, conn):
    JobQueue(conn).enqueue("onboard", {"project_id": "x"})
    body = client.get("/api/v1/state").json()
    assert [r["id"] for r in body["running_runs"]] == ["demo-run-1"]
    Run.model_validate(body["running_runs"][0])
    assert [Alert.model_validate(a).id for a in body["open_alerts"]] == ["demo-alert-1"]
    assert body["queue_length"] == 1 and body["running_jobs"] == 0 and body["previews"] == 0
    assert body["sandboxes"] is None                    # only the broker talks to Docker


def test_ac_m06_09_project(client):
    body = client.get("/api/v1/projects/demo-leave").json()
    assert Project.model_validate(body["project"]).key == "LM"
    assert body["profile"] is None
    tickets = [Ticket.model_validate(t) for t in body["tickets"]]
    assert len(tickets) == 10 and {t.status.value for t in tickets} == {
        "todo", "in_progress", "in_review", "resolved", "closed"}
    assert client.get("/api/v1/projects/nope").status_code == 404


def test_ac_m06_09_run_has_budget_totals_and_honest_unknowns(client, conn):
    body = client.get("/api/v1/runs/demo-run-1").json()
    assert Run.model_validate(body["run"]).id == "demo-run-1"
    assert body["delivery"] is None
    assert body["budget"]["preset"] == "balanced"
    assert body["budget"]["limits"]["max_tokens"] == 150000
    assert body["budget"]["calls_used"] == 8
    totals = body["totals"]
    assert totals["calls"] == 9 and totals["cache_hits"] == 1
    assert totals["cost_usd"] is None                   # some calls are unpriced: unknown, not 0
    assert totals["input_tokens"] is None and body["budget"]["tokens_used"] is None
    assert body["budget"]["tokens_known"] > 0
    assert "estimated" in totals["token_sources"] and "unknown" in totals["token_sources"]
    from factory.storage.repos import DeliveryRepo

    DeliveryRepo(conn).save(Delivery(run_id="demo-run-1", preview_url=None, zip_path=None,
                                     report_path="r.md", pass_rate=0.5, labels=["partial"],
                                     branch=None, pr_url=None))
    body = client.get("/api/v1/runs/demo-run-1").json()
    assert Delivery.model_validate(body["delivery"]).pass_rate == 0.5
    assert client.get("/api/v1/runs/nope").status_code == 404


def test_ac_m06_09_post_project_enqueues_onboard(client, conn):
    r = client.post("/api/v1/projects", json={"name": "Api project", "source_kind": "new"})
    assert r.status_code == 201
    body = r.json()
    assert Project.model_validate(body["project"]).key == "AP"
    job = JobQueue(conn).get(body["job_id"])
    assert job.kind.value == "onboard" and job.payload == {"project_id": body["project"]["id"]}


def test_ac_m06_09_post_project_validation(client):
    r = client.post("/api/v1/projects", json={"name": "", "source_kind": "github", "url": "x"})
    assert r.status_code == 422 and {"name", "url"} <= set(r.json()["errors"])
    assert client.post("/api/v1/projects", json={"nope": 1}).status_code == 422


def test_ac_m06_09_post_epic_masks_and_reports_findings(client, conn):
    r = client.post("/api/v1/projects/demo-leave/epics",
                    json={"request": f"Export leave using {KEY}", "preset": "lean",
                          "strategy": "sequential"})
    assert r.status_code == 201
    body = r.json()
    epic = Ticket.model_validate(body["epic"])
    assert epic.description == "Export leave using [REDACTED:api_key_1]"
    assert Run.model_validate(body["run"]).preset.value == "lean"
    assert body["secrets_masked"] == 1 and body["findings"][0]["kind"] == "api_key"
    assert KEY not in r.text
    job = JobQueue(conn).get(body["job_id"])
    assert job.kind.value == "run_epic" and job.payload == {"run_id": body["run"]["id"]}


def test_post_epic_errors(client):
    assert client.post("/api/v1/projects/nope/epics", json={"request": "x"}).status_code == 404
    r = client.post("/api/v1/projects/demo-leave/epics", json={"request": "", "preset": "x"})
    assert r.status_code == 422 and {"request", "preset"} <= set(r.json()["errors"])


def test_ac_m06_09_answer_alert_enqueues_resume(client, conn):
    r = client.post("/api/v1/alerts/demo-alert-1/answer", json={"answer": "include_reason"})
    assert r.status_code == 200
    body = r.json()
    assert Alert.model_validate(body["alert"]).status == "answered"
    job = JobQueue(conn).get(body["job_id"])
    assert job.kind.value == "resume" and job.payload["answer"] == "include_reason"
    again = client.post("/api/v1/alerts/demo-alert-1/answer", json={"answer": "include_reason"})
    assert again.status_code == 409
    assert client.post("/api/v1/alerts/nope/answer", json={"answer": "a"}).status_code == 404
    bad = client.post("/api/v1/alerts/demo-alert-1/answer", json={"answer": "zzz"})
    assert bad.status_code == 409          # already answered wins over option check


def test_answer_with_invalid_option_is_422(client):
    r = client.post("/api/v1/alerts/demo-alert-1/answer", json={"answer": "zzz"})
    assert r.status_code == 422 and "answer" in r.json()["errors"]


def test_resume_retries_a_run_paused_by_alert_4(client, conn):
    AlertRepo(conn).create(Alert(
        id="a4", run_id="demo-run-1", ticket_key="LM-1", kind="provider_failure", severity="P0",
        question="Provider failed", evidence="e", options=["retry", "deliver_partial"],
        default_option="deliver_partial", deadline=utcnow().replace(year=2099), status="open",
        answer=None))
    r = client.post("/api/v1/runs/demo-run-1/resume")
    assert r.status_code == 200 and r.json()["alert_id"] == "a4"
    job = JobQueue(conn).get(r.json()["job_id"])
    assert job.kind.value == "resume" and job.payload["answer"] == "retry"
    assert AlertRepo(conn).get("a4").answer == "retry"
    assert client.post("/api/v1/runs/demo-run-1/resume").status_code == 409
    assert client.post("/api/v1/runs/nope/resume").status_code == 404
    assert RunRepo(conn).get("demo-run-1") is not None


def test_scan_endpoint_reports_kinds_and_placeholders_only(client):
    r = client.post("/api/v1/scan", json={"text": f"key {KEY}"})
    body = r.json()
    assert body["found"] and body["kinds"] == ["api_key"]
    assert body["findings"][0]["placeholder"] == "[REDACTED:api_key_1]" and KEY not in r.text
    clean = client.post("/api/v1/scan", json={"text": "hello"}).json()
    assert clean == {"found": False, "kinds": [], "message": "", "findings": []}
