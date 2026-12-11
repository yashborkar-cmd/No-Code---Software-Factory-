"""Base for repositories: hold a connection, never return raw rows."""

from __future__ import annotations

import sqlite3


class Repo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
