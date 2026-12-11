"""SQLite access with the standard library `sqlite3` module.

The database file comes from `DATABASE_PATH` (default `data/app.db`). Tables are
created at start-up from `SCHEMA`; add one `CREATE TABLE IF NOT EXISTS` statement
per table.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

SCHEMA: list[str] = [
    # "CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)",
]


def database_path() -> Path:
    return Path(os.environ.get("DATABASE_PATH", "data/app.db"))


def connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        with conn:
            for statement in SCHEMA:
                conn.execute(statement)
    finally:
        conn.close()


def get_db() -> Iterator[sqlite3.Connection]:
    """FastAPI dependency: one connection per request."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
