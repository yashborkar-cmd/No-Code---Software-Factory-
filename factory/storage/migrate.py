"""Numbered SQL migrations, applied in order at start-up. Idempotent and safe when
two processes start at once (the version check happens under the write lock).

Run `python -m factory.storage.migrate` to create or upgrade `FACTORY_DATA_DIR/factory.db`.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from factory.core.errors import ConfigError
from factory.storage.db import connect, transaction

log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
_NAME_RE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")


def available_migrations(directory: Path = MIGRATIONS_DIR) -> list[tuple[int, Path]]:
    found: list[tuple[int, Path]] = []
    for path in sorted(directory.glob("*.sql")):
        match = _NAME_RE.match(path.name)
        if not match:
            raise ConfigError(f"badly named migration: {path.name}")
        found.append((int(match.group(1)), path))
    versions = [v for v, _ in found]
    if len(set(versions)) != len(versions):
        raise ConfigError("duplicate migration numbers")
    return found


def split_statements(sql: str) -> list[str]:
    """Split a script into complete statements (handles `;` inside strings)."""
    statements: list[str] = []
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement and not all(
                ln.strip().startswith("--") or not ln.strip() for ln in statement.splitlines()
            ):
                statements.append(statement)
            buffer = ""
    if buffer.strip() and not all(
        ln.strip().startswith("--") or not ln.strip() for ln in buffer.splitlines()
    ):
        raise ConfigError("migration ends with an incomplete statement")
    return statements


def current_version(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version "
                 "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return row[0] or 0


def migrate(conn: sqlite3.Connection, directory: Path = MIGRATIONS_DIR) -> int:
    """Apply every pending migration; return the resulting version."""
    for version, path in available_migrations(directory):
        with transaction(conn, immediate=True):
            if version <= current_version(conn):
                continue
            for statement in split_statements(path.read_text(encoding="utf-8")):
                conn.execute(statement)
            conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                         (version, datetime.now(UTC).isoformat()))
        log.info("migration applied", extra={"fields": {"version": version}})
    return current_version(conn)


def open_database(path: Path | str | None = None) -> sqlite3.Connection:
    """Connect to the factory database (default `FACTORY_DATA_DIR/factory.db`) and
    apply pending migrations."""
    if path is None:
        from factory.core.settings import get_settings

        path = get_settings().db_path
    conn = connect(path)
    migrate(conn)
    return conn


def main() -> None:
    from factory.core.logging import setup_logging
    from factory.core.settings import get_settings

    setup_logging()
    path = get_settings().db_path
    conn = open_database(path)
    print(f"database {path} at schema version {current_version(conn)}")
    conn.close()


if __name__ == "__main__":
    main()
