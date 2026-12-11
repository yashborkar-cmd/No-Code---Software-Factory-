"""Runs of an epic through the workflow."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from factory.core.errors import ContractError
from factory.schemas.runs import Run, RunStatus
from factory.storage.db import dt_to_str, str_to_dt, transaction
from factory.storage.repos.base import Repo


def _run(row: sqlite3.Row) -> Run:
    return Run(id=row["id"], project_id=row["project_id"], epic_key=row["epic_key"],
               strategy=row["strategy"], preset=row["preset"], status=row["status"],
               stop_reason=row["stop_reason"], started_at=str_to_dt(row["started_at"]),
               finished_at=str_to_dt(row["finished_at"]))


class RunRepo(Repo):
    def create(self, run: Run) -> Run:
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO runs (id, project_id, epic_key, strategy, preset, status, "
                "stop_reason, started_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (run.id, run.project_id, run.epic_key, run.strategy.value, run.preset.value,
                 run.status.value, run.stop_reason, dt_to_str(run.started_at),
                 dt_to_str(run.finished_at)))
        return run

    def get(self, run_id: str) -> Run | None:
        row = self.conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return _run(row) if row else None

    def set_status(self, run_id: str, status: RunStatus, stop_reason: str | None = None,
                   finished_at: datetime | None = None) -> Run:
        with transaction(self.conn):
            cur = self.conn.execute(
                "UPDATE runs SET status = ?, stop_reason = COALESCE(?, stop_reason), "
                "finished_at = COALESCE(?, finished_at) WHERE id = ?",
                (RunStatus(status).value, stop_reason, dt_to_str(finished_at), run_id))
            if cur.rowcount == 0:
                raise ContractError(f"unknown run {run_id}")
        run = self.get(run_id)
        assert run is not None
        return run

    def list_for_project(self, project_id: str) -> list[Run]:
        rows = self.conn.execute("SELECT * FROM runs WHERE project_id = ? ORDER BY started_at",
                                 (project_id,)).fetchall()
        return [_run(r) for r in rows]

    def list_by_status(self, *statuses: RunStatus) -> list[Run]:
        marks = ",".join("?" for _ in statuses)
        rows = self.conn.execute(
            f"SELECT * FROM runs WHERE status IN ({marks}) ORDER BY started_at",
            [RunStatus(s).value for s in statuses]).fetchall()
        return [_run(r) for r in rows]
