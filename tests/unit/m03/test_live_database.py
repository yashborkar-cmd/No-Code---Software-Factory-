"""T03-14: live database analysis is read-only with a timeout (AC-M03-09), on fakes.
The real Postgres check is docker-marked in tests/integration/m03/test_live_postgres.py."""

from __future__ import annotations

import logging

import pytest

from factory.core.policy import Features
from factory.onboarding.database import analyse_database, live

URL = "postgresql://reader:FakePassw0rd-123@db.example.invalid:5432/leave"


class FakeInspector:
    def get_table_names(self):
        return ["employees", "departments"]

    def get_pk_constraint(self, name):
        return {"constrained_columns": ["id"]}

    def get_unique_constraints(self, name):
        return [{"column_names": ["email"]}] if name == "employees" else []

    def get_indexes(self, name):
        return [{"name": "ix_emp_dept", "column_names": ["dept_id"], "unique": False}] \
            if name == "employees" else []

    def get_columns(self, name):
        cols = [{"name": "id", "type": "integer", "nullable": False}]
        if name == "employees":
            cols += [{"name": "email", "type": "varchar(120)", "nullable": False},
                     {"name": "dept_id", "type": "integer", "nullable": True}]
        return cols

    def get_foreign_keys(self, name):
        return [{"constrained_columns": ["dept_id"], "referred_table": "departments",
                 "referred_columns": ["id"]}] if name == "employees" else []


class FakeConn:
    def __init__(self, log, fail=False):
        self.log, self.fail = log, fail

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.log.append("close")

    def exec_driver_sql(self, sql):
        self.log.append(sql)

    def commit(self):
        self.log.append("COMMIT")

    def rollback(self):
        self.log.append("ROLLBACK")


class FakeEngine:
    def __init__(self, dialect, fail=False):
        self.dialect = type("D", (), {"name": dialect})()
        self.log: list[str] = []
        self.fail = fail

    def connect(self):
        return FakeConn(self.log)

    def dispose(self):
        self.log.append("dispose")


def _inspector(fail=False):
    def make(conn):
        conn.log.append("INSPECT")
        if fail:
            raise RuntimeError(f"connection to {URL} lost")
        return FakeInspector()
    return make


def test_ac_m03_09_postgres_read_only_transaction_and_timeout():
    engine = FakeEngine("postgresql")
    dialect, tables = live.read_schema(URL, timeout_s=2.5, engine_factory=lambda u: engine,
                                       inspector=_inspector())
    assert dialect == "postgresql"
    assert engine.log == ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = 2500",
                          "INSPECT", "ROLLBACK", "close", "dispose"]
    employees = next(t for t in tables if t.name == "employees")
    assert [(c.name, c.type, c.nullable, c.unique) for c in employees.columns] == [
        ("id", "INTEGER", False, False), ("email", "VARCHAR(120)", False, True),
        ("dept_id", "INTEGER", True, False)]
    assert employees.foreign_keys[0].ref_table == "departments"
    assert employees.indexes == ["ix_emp_dept"]


def test_ac_m03_09_mysql_read_only_session_and_timeout():
    engine = FakeEngine("mysql")
    live.read_schema(URL, timeout_s=3, engine_factory=lambda u: engine, inspector=_inspector())
    assert engine.log[:4] == ["SET SESSION TRANSACTION READ ONLY",
                              "SET SESSION max_execution_time = 3000", "COMMIT", "INSPECT"]
    assert "ROLLBACK" in engine.log


def test_ac_m03_09_unknown_dialect_refused():
    engine = FakeEngine("mssql")
    assert live.read_schema(URL, engine_factory=lambda u: engine,
                            inspector=_inspector()) == ("mssql", [])
    assert engine.log == ["dispose"]


def test_ac_m03_09_failure_rolls_back_and_never_logs_password(caplog):
    caplog.set_level(logging.DEBUG)
    engine = FakeEngine("postgresql")
    assert live.read_schema(URL, engine_factory=lambda u: engine,
                            inspector=_inspector(fail=True)) == ("postgresql", [])
    assert "ROLLBACK" in engine.log
    assert "FakePassw0rd-123" not in caplog.text
    assert "reader:[REDACTED" in caplog.text and "@db.example.invalid:5432" in caplog.text


def test_display_url():
    assert live.display_url(URL) == "postgresql://reader:[REDACTED]@db.example.invalid:5432/leave"
    assert live.display_url("postgresql://h/db") == "postgresql://h/db"


def test_live_used_only_with_flag_and_no_other_source(tmp_path, monkeypatch):
    calls = []

    def fake_read_schema(url, timeout_s):
        calls.append(url)
        return "postgresql", live._tables(FakeInspector())

    monkeypatch.setattr(live, "read_schema", fake_read_schema)
    assert analyse_database(tmp_path, live_url=URL) is None          # flag off
    profile = analyse_database(tmp_path, features=Features(live_database=True), live_url=URL)
    assert calls == [URL]
    assert (profile.engine, profile.source) == ("postgresql", "live")
    assert profile.digest == ("departments(id PK)\n"
                              "employees(id PK, email UQ, dept_id FK→departments.id)")
    assert "FakePassw0rd-123" not in profile.model_dump_json()


def test_live_url_from_settings(tmp_path, monkeypatch):
    from factory.core import settings as settings_mod

    seen = []
    monkeypatch.setattr(live, "read_schema", lambda url, timeout_s: (seen.append(url) or
                                                                     ("postgresql", [])))
    monkeypatch.setenv("DATABASE_URL_READONLY", URL)
    settings_mod.get_settings.cache_clear()
    try:
        assert analyse_database(tmp_path, features=Features(live_database=True)) is None
    finally:
        settings_mod.get_settings.cache_clear()
    assert seen == [URL]


@pytest.mark.parametrize("dialect", ["postgresql", "mysql", "mariadb"])
def test_read_only_statements_known(dialect):
    statements, _ = live.read_only_statements(dialect, 1)
    assert "READ ONLY" in statements[0]
