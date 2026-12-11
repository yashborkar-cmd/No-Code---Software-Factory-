"""Append-only board event log. Serves SSE and polling (`since`)."""

from __future__ import annotations

import sqlite3
from typing import Any

from factory.schemas.common import utcnow
from factory.schemas.tickets import TicketEvent
from factory.storage.db import dt_to_str, from_json, str_to_dt, to_json, transaction
from factory.storage.repos.base import Repo


def _event(row: sqlite3.Row) -> TicketEvent:
    return TicketEvent(id=row["id"], project_id=row["project_id"], ticket_key=row["ticket_key"],
                       kind=row["kind"], data=from_json(row["data"], {}), actor=row["actor"],
                       created_at=str_to_dt(row["created_at"]))


class EventLog(Repo):
    def append(self, project_id: str, ticket_key: str | None, kind: str, data: dict[str, Any],
               actor: str) -> TicketEvent:
        """Append one event. Inside an open transaction it joins it, so the event
        commits or rolls back together with the write it describes."""
        created_at = utcnow()
        with transaction(self.conn):
            cur = self.conn.execute(
                "INSERT INTO ticket_events (project_id, ticket_key, kind, data, actor, created_at)"
                " VALUES (?,?,?,?,?,?)",
                (project_id, ticket_key, kind, to_json(data), actor, dt_to_str(created_at)))
        return TicketEvent(id=cur.lastrowid, project_id=project_id, ticket_key=ticket_key,
                           kind=kind, data=from_json(to_json(data)), actor=actor,
                           created_at=created_at)

    def since(self, project_id: str, after_id: int = 0, limit: int = 500) -> list[TicketEvent]:
        """Events of a project with id > `after_id`, oldest first."""
        rows = self.conn.execute(
            "SELECT * FROM ticket_events WHERE project_id = ? AND id > ? ORDER BY id LIMIT ?",
            (project_id, after_id, limit)).fetchall()
        return [_event(r) for r in rows]

    def for_ticket(self, ticket_key: str) -> list[TicketEvent]:
        rows = self.conn.execute(
            "SELECT * FROM ticket_events WHERE ticket_key = ? ORDER BY id",
            (ticket_key,)).fetchall()
        return [_event(r) for r in rows]

    def latest_id(self, project_id: str) -> int:
        row = self.conn.execute("SELECT MAX(id) FROM ticket_events WHERE project_id = ?",
                                (project_id,)).fetchone()
        return row[0] or 0
