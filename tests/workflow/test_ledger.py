"""T05-03: the ledger with an atomic claim."""

from __future__ import annotations

import threading

import pytest

from factory.core.errors import ContractError
from factory.orchestration.ledger import Ledger, dependents
from factory.orchestration.tickets import TicketService
from factory.schemas.common import utcnow
from factory.schemas.plan import DevTask, ImplementationPlan
from factory.schemas.project import Project, ProjectSource
from factory.schemas.tickets import LedgerState, TicketMarker
from factory.storage.migrate import open_database
from factory.storage.repos import ProjectRepo

L = LedgerState


def _plan(svc: TicketService) -> ImplementationPlan:
    epic = svc.create_epic("p1", "E", "r")
    specs = [("T1", []), ("T2", ["T1"]), ("T3", []), ("T4", ["T2"])]
    tasks = []
    for tid, deps in specs:
        task = DevTask(id=tid, title=f"task {tid}", kind="backend", files=[], interfaces=[],
                       depends_on=deps, criteria_ids=[], ticket_key=None)
        ticket = svc.create_task("p1", epic.key, task)
        tasks.append(task.model_copy(update={"ticket_key": ticket.key}))
    return ImplementationPlan(tasks=tasks)


@pytest.fixture
def setup(deps):
    ProjectRepo(deps.conn).create(Project(
        id="p1", key="LM", name="Leave", created_at=utcnow(),
        source=ProjectSource(kind="new", url=None, branch=None, path=None)))
    return Ledger(deps.tickets), _plan(deps.tickets)


def test_release_ready_follows_dependencies(setup):
    ledger, plan = setup
    assert ledger.release_ready(plan) == ["T1", "T3"]
    assert ledger.release_ready(plan) == []
    key = {t.id: t.ticket_key for t in plan.tasks}
    for state in (L.running, L.task_check, L.merge_queue, L.done):
        ledger.move(key["T1"], state)
    assert ledger.release_ready(plan, held=["T2"]) == []
    assert ledger.release_ready(plan) == ["T2"]


def test_illegal_ledger_moves_raise(setup):
    ledger, plan = setup
    key = plan.tasks[0].ticket_key
    with pytest.raises(ContractError):
        ledger.move(key, L.done)
    ledger.move(key, L.ready)
    ledger.move(key, L.ready)                     # same state: no-op
    with pytest.raises(ContractError):
        ledger.move(key, L.merge_queue)


def test_claim_is_exclusive_across_connections(setup, deps, tmp_path):
    ledger, plan = setup
    key = plan.tasks[0].ticket_key
    ledger.release_ready(plan)
    db = tmp_path / "data" / "factory.db"
    results: list[bool] = []
    barrier = threading.Barrier(4)

    def worker():
        conn = open_database(db)
        try:
            barrier.wait()
            results.append(TicketService(conn).claim(key))
        finally:
            conn.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [False, False, False, True]
    assert ledger.state(key) == L.running


def test_park_cascades_to_dependents_only(setup, deps):
    ledger, plan = setup
    assert dependents(plan, "T1") == ["T2", "T4"]
    ledger.release_ready(plan)
    parked = ledger.park(plan, "T1", "no progress after 2 fixes")
    assert parked == ["T1", "T2", "T4"]
    states = ledger.states(plan)
    assert states == {"T1": L.parked, "T2": L.parked, "T3": L.ready, "T4": L.parked}
    key = {t.id: t.ticket_key for t in plan.tasks}
    assert deps.tickets.get(key["T1"]).markers == [TicketMarker.parked]
    assert deps.tickets.get(key["T2"]).markers == [TicketMarker.blocked]
    assert ledger.park(plan, "T1", "again") == []
    assert not ledger.all_finished(plan)
