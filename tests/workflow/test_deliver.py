"""T05-12: the deliver node: M07 hand-off, pass rate, run status (AC-M05-01)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from factory.orchestration.delivery import criteria_pass_rate
from factory.schemas.runs import Delivery, RunStatus
from factory.schemas.tickets import TicketStatus
from factory.storage.repos import EventLog
from tests.workflow.conftest import TODO_REQUEST, run_request


def test_pass_rate():
    assert criteria_pass_rate(None) is None and criteria_pass_rate({}) is None
    assert criteria_pass_rate({"AC-1": "pass", "AC-2": "fail", "AC-3": "untested",
                               "AC-4": "pass"}) == 0.5


async def test_ac_m05_01_new_app_runs_end_to_end_and_every_ticket_closes(deps):
    run, outcome = await run_request(deps, TODO_REQUEST)
    assert outcome.status == RunStatus.done
    stored = deps.runs.get(run.id)
    assert stored.status == RunStatus.done and stored.finished_at is not None
    tickets = [deps.tickets.get(run.epic_key),
               *deps.tickets.of_epic(run.project_id, run.epic_key)]
    assert len(tickets) == 1 + 2 + 4 + 3              # epic, stories, designs, tasks
    assert {t.status for t in tickets} == {TicketStatus.closed}
    report = outcome.values["test_report"]
    assert report.failed == 0 and report.criteria_coverage == {
        "AC-1": "pass", "AC-2": "pass", "AC-3": "pass"}
    delivery = deps.deliveries.get(run.id)
    assert delivery.pass_rate == 1.0 and delivery.labels == []
    assert Path(delivery.report_path).is_file()
    with zipfile.ZipFile(delivery.zip_path) as archive:
        names = set(archive.namelist())
    assert {"app/routers/todos.py", "app/models.py", "tests/test_contract.py",
            "tests/test_criteria.py", "static/index.html", "FACTORY_REPORT.md"} <= names
    assert not any(n.startswith((".venv", "__pycache__")) or "/.env" in n for n in names)
    kinds = [e.kind for e in EventLog(deps.conn).since(run.project_id)]
    assert kinds.count("run_started") == 1 and kinds.count("run_finished") == 1


async def test_deliver_hands_off_to_the_m07_builder(deps):
    seen = {}

    def build(run_id, state, d):
        seen.update(run_id=run_id, pass_rate=state["pass_rate"], labels=state["labels"],
                    status=state["run_status"])
        return Delivery(run_id=run_id, preview_url="http://127.0.0.1:9", zip_path=None,
                        report_path="r.md", pass_rate=state["pass_rate"], labels=[],
                        branch=None, pr_url=None)

    deps.build_delivery = build
    run, _outcome = await run_request(deps, TODO_REQUEST)
    assert seen == {"run_id": run.id, "pass_rate": 1.0, "labels": [], "status": "done"}
    assert deps.deliveries.get(run.id).preview_url == "http://127.0.0.1:9"
