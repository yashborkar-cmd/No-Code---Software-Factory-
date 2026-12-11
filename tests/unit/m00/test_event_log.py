"""T00-16 / AC-M00-09: one event per ticket write, in the same transaction."""

import pytest

from factory.schemas import LedgerState, TicketLink, TicketMarker, TicketStatus
from factory.storage.repos import events as events_module
from factory.storage.repos.events import EventLog
from factory.storage.repos.tickets import TicketRepo


def count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM ticket_events").fetchone()[0]


def test_ac_m00_09_each_write_appends_exactly_one_event(tmp_db, project, make_ticket) -> None:
    repo = TicketRepo(tmp_db)
    a = make_ticket(repo)
    b = make_ticket(repo)
    assert count(tmp_db) == 2
    writes = [
        lambda: repo.move(a.key, TicketStatus.in_progress, "claimed"),
        lambda: repo.set_ledger(a.key, LedgerState.running),
        lambda: repo.mark(a.key, TicketMarker.blocked),
        lambda: repo.update(a.key, priority=3),
        lambda: repo.link(TicketLink(from_key=a.key, to_key=b.key, kind="blocks")),
        lambda: repo.comment(a.key, "qa", "hello"),
    ]
    for write in writes:
        before = count(tmp_db)
        write()
        assert count(tmp_db) == before + 1
    kinds = [e.kind for e in EventLog(tmp_db).for_ticket(a.key)]
    assert kinds == ["created", "status_changed", "ledger_changed", "marker_changed", "updated",
                     "linked", "comment"]


def test_ac_m00_09_event_failure_rolls_back_write(tmp_db, project, make_ticket,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    repo = TicketRepo(tmp_db)
    ticket = make_ticket(repo)

    def broken(*args, **kwargs):
        raise RuntimeError("event log down")

    monkeypatch.setattr(events_module.EventLog, "append", broken)
    with pytest.raises(RuntimeError):
        repo.move(ticket.key, TicketStatus.closed, "done")
    with pytest.raises(RuntimeError):
        make_ticket(repo)
    assert repo.get(ticket.key).status == TicketStatus.todo
    assert len(repo.list("p1")) == 1


def test_ac_m00_09_since_returns_events_in_order(tmp_db, project, make_ticket) -> None:
    repo = TicketRepo(tmp_db)
    log = EventLog(tmp_db)
    ticket = make_ticket(repo)
    for status in (TicketStatus.in_progress, TicketStatus.in_review, TicketStatus.resolved):
        repo.move(ticket.key, status, "progress")
    events = log.since("p1")
    ids = [e.id for e in events]
    assert ids == sorted(ids) and len(ids) == 4
    assert [e.data.get("to") for e in events[1:]] == ["in_progress", "in_review", "resolved"]
    assert log.since("p1", after_id=ids[1]) == events[2:]
    assert log.since("p1", after_id=ids[0], limit=1) == [events[1]]
    assert log.latest_id("p1") == ids[-1]
    assert log.since("other") == []


def test_status_event_records_from_to_reason_actor(tmp_db, project, make_ticket) -> None:
    repo = TicketRepo(tmp_db)
    ticket = make_ticket(repo)
    repo.move(ticket.key, TicketStatus.in_progress, "claimed", actor="orchestrator")
    event = EventLog(tmp_db).for_ticket(ticket.key)[-1]
    assert event.data == {"from": "todo", "to": "in_progress", "reason": "claimed"}
    assert event.actor == "orchestrator"
