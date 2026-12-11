"""Per-request context: one SQLite connection and the repositories on it.

A connection is opened per request and closed afterwards, so threads never share one.
The policy comes from the hot-reloading `PolicyStore`, so feature flags change without
a restart.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, Request

from factory.core.policy import Policy
from factory.core.settings import Settings
from factory.storage.db import connect
from factory.storage.repos import (
    AlertRepo,
    DeliveryRepo,
    EventLog,
    JobQueue,
    PreviewRepo,
    ProjectRepo,
    RunRepo,
    TicketRepo,
    UsageRepo,
)
from factory.web.auth import User, current_user


@dataclass
class Ctx:
    conn: sqlite3.Connection
    settings: Settings
    policy: Policy
    user: User

    def __post_init__(self) -> None:
        self.projects = ProjectRepo(self.conn)
        self.tickets = TicketRepo(self.conn)
        self.runs = RunRepo(self.conn)
        self.jobs = JobQueue(self.conn)
        self.events = EventLog(self.conn)
        self.alerts = AlertRepo(self.conn)
        self.usage = UsageRepo(self.conn)
        self.deliveries = DeliveryRepo(self.conn)
        self.previews = PreviewRepo(self.conn)

    @property
    def features(self):
        return self.policy.features


def open_ctx(app, user: User) -> Ctx:
    return Ctx(conn=connect(app.state.db_path), settings=app.state.settings,
               policy=app.state.policy_store.get(), user=user)


def get_ctx(request: Request, user: User = Depends(current_user)) -> Iterator[Ctx]:
    ctx = open_ctx(request.app, user)
    try:
        yield ctx
    finally:
        ctx.conn.close()
