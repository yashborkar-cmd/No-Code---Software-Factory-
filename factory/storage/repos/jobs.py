"""Background job queue (SQLite table). Claims are atomic; stale locks can be reclaimed."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

from factory.core.ids import new_id
from factory.schemas.common import utcnow
from factory.schemas.runs import Job, JobKind
from factory.storage.db import dt_to_str, from_json, str_to_dt, to_json, transaction
from factory.storage.repos.base import Repo

DEFAULT_STALE_AFTER_S = 600.0


def _job(row: sqlite3.Row) -> Job:
    return Job(id=row["id"], kind=row["kind"], payload=from_json(row["payload"], {}),
               status=row["status"], attempts=row["attempts"], locked_by=row["locked_by"],
               created_at=str_to_dt(row["created_at"]), updated_at=str_to_dt(row["updated_at"]))


class JobQueue(Repo):
    def enqueue(self, kind: JobKind, payload: dict[str, Any] | None = None) -> Job:
        now = utcnow()
        job = Job(id=new_id(), kind=JobKind(kind), payload=payload or {}, status="queued",
                  attempts=0, locked_by=None, created_at=now, updated_at=now)
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO jobs (id, kind, payload, status, attempts, locked_by, created_at, "
                "updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (job.id, job.kind.value, to_json(job.payload), job.status, 0, None,
                 dt_to_str(now), dt_to_str(now)))
        return job

    def get(self, job_id: str) -> Job | None:
        row = self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _job(row) if row else None

    def list(self, status: str | None = None) -> list[Job]:
        if status is None:
            rows = self.conn.execute("SELECT * FROM jobs ORDER BY created_at, rowid").fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM jobs WHERE status = ? "
                                     "ORDER BY created_at, rowid", (status,)).fetchall()
        return [_job(r) for r in rows]

    def claim(self, worker_id: str, stale_after_s: float = DEFAULT_STALE_AFTER_S,
              kinds: list[JobKind] | None = None) -> Job | None:
        """Atomically move the oldest queued job (or a running job whose lock is older
        than `stale_after_s`) to running under `worker_id`. None when nothing is ready."""
        now = utcnow()
        stale_before = dt_to_str(now - timedelta(seconds=stale_after_s))
        sql = ("SELECT id FROM jobs WHERE (status = 'queued' OR "
               "(status = 'running' AND updated_at < ?))")
        args: list[Any] = [stale_before]
        if kinds:
            sql += f" AND kind IN ({','.join('?' for _ in kinds)})"
            args += [JobKind(k).value for k in kinds]
        sql += " ORDER BY created_at, rowid LIMIT 1"
        with transaction(self.conn, immediate=True):
            row = self.conn.execute(sql, args).fetchone()
            if row is None:
                return None
            self.conn.execute(
                "UPDATE jobs SET status = 'running', locked_by = ?, attempts = attempts + 1, "
                "updated_at = ? WHERE id = ?", (worker_id, dt_to_str(now), row["id"]))
            job = self.get(row["id"])
        return job

    def _finish(self, job_id: str, worker_id: str, status: str,
                payload: dict[str, Any] | None) -> bool:
        with transaction(self.conn):
            sets, args = "status = ?, updated_at = ?", [status, dt_to_str(utcnow())]
            if status == "queued":
                sets += ", locked_by = NULL"
            if payload is not None:
                sets += ", payload = ?"
                args.append(to_json(payload))
            cur = self.conn.execute(
                f"UPDATE jobs SET {sets} WHERE id = ? AND locked_by = ? AND status = 'running'",
                [*args, job_id, worker_id])
        return cur.rowcount == 1

    def heartbeat(self, job_id: str, worker_id: str) -> bool:
        """Refresh the lock. False if the job was reclaimed by another worker."""
        with transaction(self.conn):
            cur = self.conn.execute(
                "UPDATE jobs SET updated_at = ? WHERE id = ? AND locked_by = ? "
                "AND status = 'running'", (dt_to_str(utcnow()), job_id, worker_id))
        return cur.rowcount == 1

    def complete(self, job_id: str, worker_id: str) -> bool:
        return self._finish(job_id, worker_id, "done", None)

    def fail(self, job_id: str, worker_id: str, requeue: bool = False,
             payload: dict[str, Any] | None = None) -> bool:
        """Mark failed, or put back in the queue when `requeue` is true."""
        return self._finish(job_id, worker_id, "queued" if requeue else "failed", payload)
