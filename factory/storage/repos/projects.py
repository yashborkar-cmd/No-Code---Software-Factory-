"""Projects and their onboarding profiles."""

from __future__ import annotations

import sqlite3

from factory.core.errors import ContractError
from factory.schemas.project import Project, ProjectProfile, ProjectSource
from factory.storage.db import dt_to_str, str_to_dt, transaction
from factory.storage.repos.base import Repo


def _project(row: sqlite3.Row) -> Project:
    return Project(id=row["id"], key=row["key"], name=row["name"],
                   source=ProjectSource.model_validate_json(row["source"]),
                   created_at=str_to_dt(row["created_at"]))


class ProjectRepo(Repo):
    def create(self, project: Project) -> Project:
        with transaction(self.conn):
            try:
                self.conn.execute(
                    "INSERT INTO projects (id, key, name, source, created_at) VALUES (?,?,?,?,?)",
                    (project.id, project.key, project.name, project.source.model_dump_json(),
                     dt_to_str(project.created_at)))
            except sqlite3.IntegrityError as exc:
                raise ContractError(f"project id or key already exists: {project.key}") from exc
            self.conn.execute("INSERT INTO project_counters (project_id) VALUES (?)",
                              (project.id,))
        return project

    def get(self, project_id: str) -> Project | None:
        row = self.conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return _project(row) if row else None

    def get_by_key(self, key: str) -> Project | None:
        row = self.conn.execute("SELECT * FROM projects WHERE key = ?", (key,)).fetchone()
        return _project(row) if row else None

    def list(self) -> list[Project]:
        rows = self.conn.execute("SELECT * FROM projects ORDER BY created_at, key").fetchall()
        return [_project(r) for r in rows]

    def save_profile(self, profile: ProjectProfile) -> ProjectProfile:
        """Insert or replace the profile for (project, fingerprint)."""
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO project_profiles (project_id, fingerprint, data, created_at) "
                "VALUES (?,?,?,?) ON CONFLICT (project_id, fingerprint) "
                "DO UPDATE SET data = excluded.data, created_at = excluded.created_at",
                (profile.project_id, profile.fingerprint, profile.model_dump_json(),
                 dt_to_str(profile.created_at)))
        return profile

    def get_profile(self, project_id: str, fingerprint: str | None = None) -> ProjectProfile | None:
        """The profile for a fingerprint, or the latest one when no fingerprint is given."""
        if fingerprint is None:
            row = self.conn.execute(
                "SELECT data FROM project_profiles WHERE project_id = ? "
                "ORDER BY created_at DESC LIMIT 1", (project_id,)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT data FROM project_profiles WHERE project_id = ? AND fingerprint = ?",
                (project_id, fingerprint)).fetchone()
        return ProjectProfile.model_validate_json(row["data"]) if row else None
