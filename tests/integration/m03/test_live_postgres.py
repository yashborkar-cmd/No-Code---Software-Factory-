"""T03-14: live Postgres analysis against a real server (docker-marked, AC-M03-09).

Starts a `postgres:16-alpine` container, or uses `M03_LIVE_POSTGRES_URL` when set (for
running this test from inside a container). Needs SQLAlchemy and psycopg (`.[live]`).
"""

from __future__ import annotations

import os
import time
import uuid

import pytest

pytestmark = pytest.mark.docker

DDL = [
    "CREATE TABLE departments (id SERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE)",
    "CREATE TABLE employees (id SERIAL PRIMARY KEY, email TEXT NOT NULL UNIQUE, "
    "dept_id INTEGER REFERENCES departments(id))",
    "INSERT INTO departments (name) VALUES ('ROW-DATA-MARKER')",
]


def _drivers():
    try:
        import psycopg  # noqa: F401
        import sqlalchemy  # noqa: F401
    except Exception as exc:  # ImportError, or a blocked native extension
        pytest.skip(f"live database drivers unavailable: {type(exc).__name__}")


@pytest.fixture
def postgres_url():
    _drivers()
    url = os.environ.get("M03_LIVE_POSTGRES_URL")
    if url:
        yield url
        return
    import docker

    client = docker.from_env()
    password = uuid.uuid4().hex
    container = client.containers.run(
        "postgres:16-alpine", detach=True, environment={"POSTGRES_PASSWORD": password},
        ports={"5432/tcp": ("127.0.0.1", None)}, labels={"factory.kind": "m03-test"})
    try:
        container.reload()
        port = container.ports["5432/tcp"][0]["HostPort"]
        yield f"postgresql+psycopg://postgres:{password}@127.0.0.1:{port}/postgres"
    finally:
        container.remove(force=True)


def _wait_and_seed(url):
    from sqlalchemy import create_engine

    engine = create_engine(url)
    for _ in range(60):
        try:
            with engine.begin() as conn:
                conn.exec_driver_sql("DROP TABLE IF EXISTS employees, departments")
                for statement in DDL:
                    conn.exec_driver_sql(statement)
            break
        except Exception:
            time.sleep(1)
    engine.dispose()


def test_ac_m03_09_live_postgres_read_only_with_timeout(postgres_url):
    from sqlalchemy import create_engine, event

    from factory.onboarding.database import live

    _wait_and_seed(postgres_url)
    statements: list[str] = []
    checks: dict[str, str] = {}

    def engine_factory(url):
        engine = create_engine(url)
        event.listen(engine, "before_cursor_execute",
                     lambda conn, cursor, stmt, *a: statements.append(stmt))
        return engine

    def inspector(conn):
        checks["read_only"] = conn.exec_driver_sql("SHOW transaction_read_only").scalar()
        checks["timeout"] = conn.exec_driver_sql("SHOW statement_timeout").scalar()
        from sqlalchemy import inspect

        return inspect(conn)

    dialect, tables = live.read_schema(postgres_url, timeout_s=5,
                                       engine_factory=engine_factory, inspector=inspector)
    assert dialect == "postgresql"
    assert checks == {"read_only": "on", "timeout": "5s"}
    assert statements[:2] == ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = 5000"]
    names = {t.name: t for t in tables}
    assert set(names) == {"departments", "employees"}
    assert names["employees"].foreign_keys[0].ref_table == "departments"
    assert [c.unique for c in names["employees"].columns] == [False, True, False]
    for statement in statements:
        assert "FROM departments" not in statement and "FROM employees" not in statement
    assert "ROW-DATA-MARKER" not in str([t.model_dump() for t in tables])
