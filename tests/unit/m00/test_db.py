"""T00-12: connection helper (WAL, foreign keys, transactions)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from factory.storage.db import connect, dt_to_str, from_json, str_to_dt, to_json, transaction


def test_pragmas(raw_db) -> None:
    assert raw_db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert raw_db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_creates_parent_folder(db_path) -> None:
    assert not db_path.parent.exists()
    conn = connect(db_path)
    conn.close()
    assert db_path.exists()


def test_foreign_keys_enforced(raw_db) -> None:
    raw_db.execute("CREATE TABLE a (id INTEGER PRIMARY KEY)")
    raw_db.execute("CREATE TABLE b (a_id INTEGER REFERENCES a(id))")
    with pytest.raises(Exception):
        raw_db.execute("INSERT INTO b VALUES (99)")


def test_transaction_commits_and_rolls_back(raw_db) -> None:
    raw_db.execute("CREATE TABLE t (x INTEGER)")
    with transaction(raw_db):
        raw_db.execute("INSERT INTO t VALUES (1)")
    with pytest.raises(RuntimeError):
        with transaction(raw_db):
            raw_db.execute("INSERT INTO t VALUES (2)")
            raise RuntimeError("boom")
    assert [r[0] for r in raw_db.execute("SELECT x FROM t")] == [1]


def test_nested_transaction_joins_outer(raw_db) -> None:
    raw_db.execute("CREATE TABLE t (x INTEGER)")
    with pytest.raises(RuntimeError):
        with transaction(raw_db, immediate=True):
            raw_db.execute("INSERT INTO t VALUES (1)")
            with transaction(raw_db):
                raw_db.execute("INSERT INTO t VALUES (2)")
            raise RuntimeError("outer fails")
    assert raw_db.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0


def test_rows_are_mappings(raw_db) -> None:
    row = raw_db.execute("SELECT 1 AS one").fetchone()
    assert row["one"] == 1


def test_json_and_datetime_helpers() -> None:
    assert from_json(to_json({"b": [1, None]})) == {"b": [1, None]}
    assert from_json(None, []) == []
    local = datetime(2026, 12, 11, 15, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    stored = dt_to_str(local)
    assert stored == "2026-12-11T09:30:00+00:00"
    assert str_to_dt(stored) == local
    assert str_to_dt(stored).tzinfo is not None
    with pytest.raises(ValueError):
        dt_to_str(datetime(2026, 1, 1))
    assert dt_to_str(None) is None and str_to_dt(None) is None
    assert str_to_dt(dt_to_str(datetime.now(UTC))) is not None
