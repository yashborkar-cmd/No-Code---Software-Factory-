"""Shared fixtures for M00 tests."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from factory.storage.db import connect


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "factory.db"


@pytest.fixture
def raw_db(db_path: Path) -> Iterator:
    conn = connect(db_path)
    yield conn
    conn.close()


@pytest.fixture
def tmp_db(db_path: Path) -> Iterator:
    """A migrated temporary database."""
    from factory.storage.migrate import open_database

    conn = open_database(db_path)
    yield conn
    conn.close()


@pytest.fixture
def project(tmp_db):
    from factory.schemas import Project, ProjectSource, utcnow
    from factory.storage.repos.projects import ProjectRepo

    return ProjectRepo(tmp_db).create(
        Project(id="p1", key="LM", name="Leave management",
                source=ProjectSource(kind="new"), created_at=utcnow()))


def _make_ticket(repo, project_id: str = "p1", **overrides):
    from factory.schemas import Ticket, utcnow

    now = utcnow()
    data = {"key": repo.next_key(project_id), "project_id": project_id, "epic_key": None,
            "type": "task", "title": "Task", "description": "", "status": "todo",
            "ledger_state": None, "priority": 10, "assignee": "developer", "criteria_ids": [],
            "attempts": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": None, "markers": [],
            "created_at": now, "updated_at": now}
    data.update(overrides)
    return repo.create(Ticket(**data))


@pytest.fixture
def make_ticket():
    """`make_ticket(repo, **overrides)` allocates a key and creates a task ticket."""
    return _make_ticket
