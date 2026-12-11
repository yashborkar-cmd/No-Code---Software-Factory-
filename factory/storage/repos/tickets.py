"""Tickets, links and comments. Keys are allocated atomically per project.

Only the ticket service (M05) and the seed script write through this repository.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from factory.core.errors import ContractError
from factory.core.ids import new_id, parse_ticket_key, ticket_key
from factory.schemas.common import utcnow
from factory.schemas.tickets import (
    Comment,
    LedgerState,
    Ticket,
    TicketLink,
    TicketMarker,
    TicketStatus,
    TicketType,
)
from factory.storage.db import dt_to_str, from_json, str_to_dt, to_json, transaction
from factory.storage.repos.base import Repo
from factory.storage.repos.events import EventLog

UPDATABLE = {"title", "description", "priority", "assignee", "criteria_ids", "attempts",
             "tokens_in", "tokens_out", "cost_usd", "epic_key"}


def _ticket(row: sqlite3.Row) -> Ticket:
    return Ticket(
        key=row["key"], project_id=row["project_id"], epic_key=row["epic_key"], type=row["type"],
        title=row["title"], description=row["description"], status=row["status"],
        ledger_state=row["ledger_state"], priority=row["priority"], assignee=row["assignee"],
        criteria_ids=from_json(row["criteria_ids"], []), attempts=row["attempts"],
        tokens_in=row["tokens_in"], tokens_out=row["tokens_out"], cost_usd=row["cost_usd"],
        markers=from_json(row["markers"], []), created_at=str_to_dt(row["created_at"]),
        updated_at=str_to_dt(row["updated_at"]))


def _comment(row: sqlite3.Row) -> Comment:
    return Comment(id=row["id"], ticket_key=row["ticket_key"], author=row["author"],
                   body=row["body"], created_at=str_to_dt(row["created_at"]))


class TicketRepo(Repo):
    # ---- keys -----------------------------------------------------------------
    def next_key(self, project_id: str) -> str:
        """Allocate the next key (`LM-1`, `LM-2`, ...) atomically."""
        with transaction(self.conn, immediate=True):
            row = self.conn.execute(
                "UPDATE project_counters SET next_number = next_number + 1 "
                "WHERE project_id = ? RETURNING next_number - 1 AS number",
                (project_id,)).fetchone()
            if row is None:
                raise ContractError(f"unknown project {project_id}")
            key_row = self.conn.execute("SELECT key FROM projects WHERE id = ?",
                                        (project_id,)).fetchone()
        return ticket_key(key_row["key"], row["number"])

    # ---- reads ----------------------------------------------------------------
    def get(self, key: str) -> Ticket | None:
        row = self.conn.execute("SELECT * FROM tickets WHERE key = ?", (key,)).fetchone()
        return _ticket(row) if row else None

    def require(self, key: str) -> Ticket:
        ticket = self.get(key)
        if ticket is None:
            raise ContractError(f"unknown ticket {key}")
        return ticket

    def list(self, project_id: str, *, status: TicketStatus | None = None,
             type: TicketType | None = None, epic_key: str | None = None) -> list[Ticket]:
        sql, args = "SELECT * FROM tickets WHERE project_id = ?", [project_id]
        if status is not None:
            sql, args = sql + " AND status = ?", [*args, TicketStatus(status).value]
        if type is not None:
            sql, args = sql + " AND type = ?", [*args, TicketType(type).value]
        if epic_key is not None:
            sql, args = sql + " AND epic_key = ?", [*args, epic_key]
        tickets = [_ticket(r) for r in self.conn.execute(sql, args).fetchall()]
        return sorted(tickets, key=lambda t: (t.priority, parse_ticket_key(t.key)[1]))

    def links(self, key: str) -> list[TicketLink]:
        rows = self.conn.execute(
            "SELECT * FROM ticket_links WHERE from_key = ? OR to_key = ? "
            "ORDER BY from_key, to_key, kind", (key, key)).fetchall()
        return [TicketLink(from_key=r["from_key"], to_key=r["to_key"], kind=r["kind"])
                for r in rows]

    def blockers(self, key: str) -> list[str]:
        """Keys of tickets that block `key`."""
        rows = self.conn.execute(
            "SELECT from_key FROM ticket_links WHERE to_key = ? AND kind = 'blocks' "
            "ORDER BY from_key", (key,)).fetchall()
        return [r["from_key"] for r in rows]

    def comments(self, key: str) -> list[Comment]:
        rows = self.conn.execute(
            "SELECT * FROM comments WHERE ticket_key = ? ORDER BY created_at, rowid",
            (key,)).fetchall()
        return [_comment(r) for r in rows]

    # ---- writes ---------------------------------------------------------------
    def _event(self, project_id: str, key: str | None, kind: str, data: dict[str, Any],
               actor: str) -> None:
        """Every ticket write appends exactly one event, inside the write's transaction."""
        EventLog(self.conn).append(project_id, key, kind, data, actor)

    def create(self, ticket: Ticket, actor: str = "orchestrator") -> Ticket:
        project = self.conn.execute("SELECT key FROM projects WHERE id = ?",
                                    (ticket.project_id,)).fetchone()
        if project is None:
            raise ContractError(f"unknown project {ticket.project_id}")
        if parse_ticket_key(ticket.key)[0] != project["key"]:
            raise ContractError(f"ticket {ticket.key} does not belong to project {project['key']}")
        with transaction(self.conn):
            try:
                self.conn.execute(
                    "INSERT INTO tickets (key, project_id, epic_key, type, title, description, "
                    "status, ledger_state, priority, assignee, criteria_ids, attempts, tokens_in, "
                    "tokens_out, cost_usd, markers, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ticket.key, ticket.project_id, ticket.epic_key, ticket.type.value,
                     ticket.title, ticket.description, ticket.status.value,
                     ticket.ledger_state.value if ticket.ledger_state else None, ticket.priority,
                     ticket.assignee, to_json(ticket.criteria_ids), ticket.attempts,
                     ticket.tokens_in, ticket.tokens_out, ticket.cost_usd,
                     to_json([m.value for m in ticket.markers]), dt_to_str(ticket.created_at),
                     dt_to_str(ticket.updated_at)))
            except sqlite3.IntegrityError as exc:
                raise ContractError(f"ticket {ticket.key} already exists") from exc
            self._event(ticket.project_id, ticket.key, "created",
                        {"type": ticket.type.value, "title": ticket.title,
                         "status": ticket.status.value}, actor)
        return ticket

    def _set(self, key: str, columns: dict[str, Any]) -> Ticket:
        ticket = self.require(key)
        assignments = ", ".join(f"{c} = ?" for c in columns)
        self.conn.execute(f"UPDATE tickets SET {assignments}, updated_at = ? WHERE key = ?",
                          [*columns.values(), dt_to_str(utcnow()), key])
        return ticket

    def move(self, key: str, to: TicketStatus, reason: str, actor: str = "orchestrator") -> None:
        to = TicketStatus(to)
        with transaction(self.conn, immediate=True):
            before = self._set(key, {"status": to.value})
            self._event(before.project_id, key, "status_changed",
                        {"from": before.status.value, "to": to.value, "reason": reason}, actor)

    def set_ledger(self, key: str, state: LedgerState | None,
                   actor: str = "orchestrator") -> None:
        value = LedgerState(state).value if state is not None else None
        with transaction(self.conn, immediate=True):
            before = self._set(key, {"ledger_state": value})
            self._event(before.project_id, key, "ledger_changed",
                        {"from": before.ledger_state.value if before.ledger_state else None,
                         "to": value}, actor)

    def mark(self, key: str, marker: TicketMarker, on: bool = True,
             actor: str = "orchestrator") -> None:
        marker = TicketMarker(marker)
        with transaction(self.conn, immediate=True):
            ticket = self.require(key)
            markers = [m for m in ticket.markers if m != marker] + ([marker] if on else [])
            self._set(key, {"markers": to_json([m.value for m in markers])})
            self._event(ticket.project_id, key, "marker_changed",
                        {"marker": marker.value, "on": on}, actor)

    def update(self, key: str, actor: str = "orchestrator", **changes: Any) -> Ticket:
        """Change plain fields (title, priority, tokens, cost, ...). `cost_usd=None` means
        unknown and is stored as NULL."""
        unknown = set(changes) - UPDATABLE
        if unknown:
            raise ContractError(f"fields not updatable here: {sorted(unknown)}")
        with transaction(self.conn, immediate=True):
            current = self.require(key)
            merged = Ticket.model_validate({**current.model_dump(), **changes})
            columns = {name: (to_json(getattr(merged, name)) if name == "criteria_ids"
                              else getattr(merged, name)) for name in changes}
            self._set(key, columns)
            self._event(current.project_id, key, "updated",
                        {name: getattr(merged, name) for name in changes}, actor)
        return self.require(key)

    def link(self, link: TicketLink, actor: str = "orchestrator") -> None:
        source = self.require(link.from_key)
        self.require(link.to_key)
        with transaction(self.conn):
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO ticket_links (from_key, to_key, kind) VALUES (?,?,?)",
                (link.from_key, link.to_key, link.kind))
            if cur.rowcount:
                self._event(source.project_id, link.from_key, "linked",
                            link.model_dump(), actor)

    def comment(self, key: str, author: str, body: str) -> Comment:
        ticket = self.require(key)
        comment = Comment(id=new_id(), ticket_key=key, author=author, body=body,
                          created_at=utcnow())
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO comments (id, ticket_key, author, body, created_at) "
                "VALUES (?,?,?,?,?)",
                (comment.id, key, author, body, dt_to_str(comment.created_at)))
            self._event(ticket.project_id, key, "comment",
                        {"comment_id": comment.id, "author": author}, author)
        return comment
