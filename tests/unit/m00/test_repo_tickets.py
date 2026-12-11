"""T00-15 / AC-M00-07: ticket repository, atomic keys, links and comments."""

import threading
from pathlib import Path

import pytest

from factory.core.errors import ContractError
from factory.schemas import (
    LedgerState,
    Ticket,
    TicketLink,
    TicketMarker,
    TicketStatus,
    TicketType,
    utcnow,
)
from factory.storage.db import connect
from factory.storage.repos.tickets import TicketRepo


def make(repo: TicketRepo, project_id: str = "p1", **overrides) -> Ticket:
    now = utcnow()
    data = dict(key=repo.next_key(project_id), project_id=project_id, epic_key=None,
                type="task", title="Task", description="", status="todo", ledger_state=None,
                priority=10, assignee="developer", criteria_ids=[], attempts=0, tokens_in=0,
                tokens_out=0, cost_usd=None, markers=[], created_at=now, updated_at=now)
    data.update(overrides)
    return repo.create(Ticket(**data))


def test_ac_m00_07_sequential_keys(tmp_db, project) -> None:
    repo = TicketRepo(tmp_db)
    assert [repo.next_key("p1") for _ in range(3)] == ["LM-1", "LM-2", "LM-3"]
    with pytest.raises(ContractError):
        repo.next_key("missing")


def test_ac_m00_07_concurrent_allocation(db_path: Path, tmp_db, project) -> None:
    results: list[list[str]] = [[], []]
    errors: list[Exception] = []

    def allocate(slot: int) -> None:
        conn = connect(db_path)
        repo = TicketRepo(conn)
        try:
            for _ in range(50):
                results[slot].append(repo.next_key("p1"))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=allocate, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    keys = results[0] + results[1]
    assert len(keys) == len(set(keys)) == 100
    assert sorted(int(k.split("-")[1]) for k in keys) == list(range(1, 101))
    for slot in results:  # each worker sees its own keys in increasing order
        numbers = [int(k.split("-")[1]) for k in slot]
        assert numbers == sorted(numbers)


def test_create_get_list(tmp_db, project) -> None:
    repo = TicketRepo(tmp_db)
    epic = make(repo, type="epic", title="Leave management", assignee="user", priority=0)
    task = make(repo, epic_key=epic.key, priority=5)
    bug = make(repo, epic_key=epic.key, type="bug", priority=1)
    assert repo.get(task.key) == task
    assert [t.key for t in repo.list("p1")] == [epic.key, bug.key, task.key]
    assert repo.list("p1", type=TicketType.bug) == [bug]
    assert {t.key for t in repo.list("p1", epic_key=epic.key)} == {task.key, bug.key}
    assert repo.get("LM-99") is None


def test_create_rejects_wrong_project_and_duplicates(tmp_db, project) -> None:
    repo = TicketRepo(tmp_db)
    now = utcnow()
    with pytest.raises(ContractError):
        repo.create(Ticket(key="XY-1", project_id="p1", epic_key=None, type="task", title="t",
                           description="", status="todo", ledger_state=None, priority=0,
                           assignee="u", criteria_ids=[], attempts=0, tokens_in=0, tokens_out=0,
                           cost_usd=None, markers=[], created_at=now, updated_at=now))
    ticket = make(repo)
    with pytest.raises(ContractError):
        repo.create(ticket)


def test_move_ledger_markers_update(tmp_db, project) -> None:
    repo = TicketRepo(tmp_db)
    ticket = make(repo)
    repo.move(ticket.key, TicketStatus.in_progress, "claimed")
    repo.set_ledger(ticket.key, LedgerState.running)
    repo.mark(ticket.key, TicketMarker.blocked)
    repo.mark(ticket.key, TicketMarker.blocked)
    repo.mark(ticket.key, TicketMarker.unsafe)
    repo.mark(ticket.key, TicketMarker.blocked, on=False)
    updated = repo.update(ticket.key, priority=1, tokens_in=120, criteria_ids=["AC-1"])
    assert updated.status == TicketStatus.in_progress
    assert updated.ledger_state == LedgerState.running
    assert updated.markers == [TicketMarker.unsafe]
    assert (updated.priority, updated.tokens_in, updated.criteria_ids) == (1, 120, ["AC-1"])
    assert updated.cost_usd is None
    assert updated.updated_at >= ticket.updated_at
    with pytest.raises(ContractError):
        repo.update(ticket.key, status="closed")
    with pytest.raises(ContractError):
        repo.move("LM-404", TicketStatus.closed, "x")


def test_links_and_comments(tmp_db, project) -> None:
    repo = TicketRepo(tmp_db)
    a, b, c = make(repo), make(repo), make(repo)
    repo.link(TicketLink(from_key=a.key, to_key=c.key, kind="blocks"))
    repo.link(TicketLink(from_key=b.key, to_key=c.key, kind="blocks"))
    repo.link(TicketLink(from_key=b.key, to_key=c.key, kind="blocks"))
    repo.link(TicketLink(from_key=a.key, to_key=b.key, kind="relates"))
    assert repo.blockers(c.key) == [a.key, b.key]
    assert len(repo.links(b.key)) == 2
    with pytest.raises(ContractError):
        repo.link(TicketLink(from_key=a.key, to_key="LM-404", kind="blocks"))
    first = repo.comment(c.key, "qa", "tests added")
    repo.comment(c.key, "reviewer", "looks fine")
    comments = repo.comments(c.key)
    assert [x.author for x in comments] == ["qa", "reviewer"]
    assert comments[0] == first
