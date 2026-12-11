"""Deliveries (one per run) and local previews."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from factory.core.interfaces import PreviewHandle
from factory.schemas.common import utcnow
from factory.schemas.runs import Delivery
from factory.storage.db import dt_to_str, from_json, str_to_dt, to_json, transaction
from factory.storage.repos.base import Repo


def _delivery(row: sqlite3.Row) -> Delivery:
    return Delivery(run_id=row["run_id"], preview_url=row["preview_url"],
                    zip_path=row["zip_path"], report_path=row["report_path"],
                    pass_rate=row["pass_rate"], labels=from_json(row["labels"], []),
                    branch=row["branch"], pr_url=row["pr_url"])


class DeliveryRepo(Repo):
    def save(self, delivery: Delivery) -> Delivery:
        """Insert or replace the delivery of a run."""
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO deliveries (run_id, preview_url, zip_path, report_path, pass_rate, "
                "labels, branch, pr_url, created_at) VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT (run_id) DO UPDATE SET preview_url = excluded.preview_url, "
                "zip_path = excluded.zip_path, report_path = excluded.report_path, "
                "pass_rate = excluded.pass_rate, labels = excluded.labels, "
                "branch = excluded.branch, pr_url = excluded.pr_url",
                (delivery.run_id, delivery.preview_url, delivery.zip_path, delivery.report_path,
                 delivery.pass_rate, to_json([lb.value for lb in delivery.labels]),
                 delivery.branch, delivery.pr_url, dt_to_str(utcnow())))
        return delivery

    def get(self, run_id: str) -> Delivery | None:
        row = self.conn.execute("SELECT * FROM deliveries WHERE run_id = ?",
                                (run_id,)).fetchone()
        return _delivery(row) if row else None


class PreviewRepo(Repo):
    """Records of running local previews (used by M02's preview manager and reaper)."""

    def add(self, handle: PreviewHandle, run_id: str | None) -> PreviewHandle:
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO previews (id, run_id, url, container_id, expires_at, status, "
                "created_at) VALUES (?,?,?,?,?,'running',?)",
                (handle.id, run_id, handle.url, handle.container_id,
                 dt_to_str(handle.expires_at), dt_to_str(utcnow())))
        return handle

    def _handles(self, sql: str, args: tuple) -> list[PreviewHandle]:
        return [PreviewHandle(id=r["id"], url=r["url"], container_id=r["container_id"],
                              expires_at=str_to_dt(r["expires_at"]))
                for r in self.conn.execute(sql, args).fetchall()]

    def running(self) -> list[PreviewHandle]:
        return self._handles("SELECT * FROM previews WHERE status = 'running' "
                             "ORDER BY created_at", ())

    def expired(self, now: datetime | None = None) -> list[PreviewHandle]:
        return self._handles("SELECT * FROM previews WHERE status = 'running' AND "
                             "expires_at <= ? ORDER BY expires_at",
                             (dt_to_str(now or utcnow()),))

    def stop(self, preview_id: str) -> None:
        with transaction(self.conn):
            self.conn.execute("UPDATE previews SET status = 'stopped' WHERE id = ?",
                              (preview_id,))
