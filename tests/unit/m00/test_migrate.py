"""T00-13 / AC-M00-06: migrations create every table and are idempotent."""

import sqlite3
import threading
from pathlib import Path

import pytest

from factory.core.errors import ConfigError
from factory.storage.db import connect
from factory.storage.migrate import available_migrations, current_version, migrate, split_statements

TABLES = {"projects", "project_profiles", "runs", "jobs", "tickets", "ticket_links", "comments",
          "ticket_events", "alerts", "usage_records", "llm_cache", "deliveries", "previews",
          "schema_version"}


def tables(conn) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {r[0] for r in rows}


def test_ac_m00_06_creates_all_tables(raw_db) -> None:
    version = migrate(raw_db)
    assert tables(raw_db) >= TABLES
    assert version == max(v for v, _ in available_migrations())


def test_ac_m00_06_idempotent(raw_db) -> None:
    first = migrate(raw_db)
    before = tables(raw_db)
    assert migrate(raw_db) == first
    assert tables(raw_db) == before
    count = raw_db.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0]
    assert count == len(available_migrations())


def test_ac_m00_06_concurrent_start(db_path: Path) -> None:
    connect(db_path).close()
    errors: list[Exception] = []

    def run() -> None:
        conn = connect(db_path)
        try:
            migrate(conn)
        except Exception as exc:
            errors.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    conn = connect(db_path)
    assert current_version(conn) == len(available_migrations())


def test_failed_migration_rolls_back(tmp_path: Path, raw_db) -> None:
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "001_ok.sql").write_text("CREATE TABLE a (x INTEGER);", encoding="utf-8")
    (tmp_path / "m" / "002_bad.sql").write_text(
        "CREATE TABLE b (x INTEGER);\nINSERT INTO missing VALUES (1);", encoding="utf-8")
    with pytest.raises(sqlite3.OperationalError):
        migrate(raw_db, tmp_path / "m")
    assert current_version(raw_db) == 1
    assert "b" not in tables(raw_db)


def test_split_statements() -> None:
    sql = "-- c\nCREATE TABLE a (x TEXT DEFAULT ';');\n\nINSERT INTO a VALUES ('x;y');\n-- end\n"
    assert len(split_statements(sql)) == 2


def test_bad_migration_name(tmp_path: Path) -> None:
    (tmp_path / "init.sql").write_text("", encoding="utf-8")
    with pytest.raises(ConfigError):
        available_migrations(tmp_path)
