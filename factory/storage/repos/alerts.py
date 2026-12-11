"""Human alerts (4, 7, 10) and their answers."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from factory.core.errors import ContractError
from factory.schemas.alerts import Alert
from factory.schemas.common import utcnow
from factory.storage.db import dt_to_str, from_json, str_to_dt, to_json, transaction
from factory.storage.repos.base import Repo


def _alert(row: sqlite3.Row) -> Alert:
    return Alert(id=row["id"], run_id=row["run_id"], ticket_key=row["ticket_key"],
                 kind=row["kind"], severity=row["severity"], question=row["question"],
                 evidence=row["evidence"], options=from_json(row["options"], []),
                 default_option=row["default_option"], deadline=str_to_dt(row["deadline"]),
                 status=row["status"], answer=row["answer"])


class AlertRepo(Repo):
    def create(self, alert: Alert) -> Alert:
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO alerts (id, run_id, ticket_key, kind, severity, question, evidence, "
                "options, default_option, deadline, status, answer) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (alert.id, alert.run_id, alert.ticket_key, alert.kind.value,
                 alert.severity.value, alert.question, alert.evidence, to_json(alert.options),
                 alert.default_option, dt_to_str(alert.deadline), alert.status, alert.answer))
        return alert

    def get(self, alert_id: str) -> Alert | None:
        row = self.conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        return _alert(row) if row else None

    def list(self, run_id: str | None = None, status: str | None = None) -> list[Alert]:
        sql, args = "SELECT * FROM alerts WHERE 1=1", []
        if run_id is not None:
            sql, args = sql + " AND run_id = ?", [*args, run_id]
        if status is not None:
            sql, args = sql + " AND status = ?", [*args, status]
        rows = self.conn.execute(sql + " ORDER BY deadline, id", args).fetchall()
        return [_alert(r) for r in rows]

    def list_open(self, run_id: str | None = None) -> list[Alert]:
        return self.list(run_id, "open")

    def due(self, now: datetime | None = None) -> list[Alert]:
        """Open alerts whose deadline has passed (to be defaulted)."""
        rows = self.conn.execute(
            "SELECT * FROM alerts WHERE status = 'open' AND deadline <= ? ORDER BY deadline",
            (dt_to_str(now or utcnow()),)).fetchall()
        return [_alert(r) for r in rows]

    def _close(self, alert_id: str, status: str, answer: str | None) -> Alert:
        with transaction(self.conn, immediate=True):
            alert = self.get(alert_id)
            if alert is None:
                raise ContractError(f"unknown alert {alert_id}")
            if alert.status != "open":
                raise ContractError(f"alert {alert_id} is already {alert.status}")
            value = alert.default_option if answer is None else answer
            if alert.options and value not in alert.options:
                raise ContractError(f"answer is not one of the alert's options: {value!r}")
            self.conn.execute("UPDATE alerts SET status = ?, answer = ? WHERE id = ?",
                              (status, value, alert_id))
        return self.get(alert_id)  # type: ignore[return-value]

    def answer(self, alert_id: str, answer: str) -> Alert:
        return self._close(alert_id, "answered", answer)

    def default(self, alert_id: str) -> Alert:
        """Apply the safe default after the deadline."""
        return self._close(alert_id, "defaulted", None)
