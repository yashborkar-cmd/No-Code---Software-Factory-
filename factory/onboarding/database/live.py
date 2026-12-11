"""Live database schema (flag `features.live_database`, URL from `DATABASE_URL_READONLY`).

Schema only, through SQLAlchemy `inspect()`, inside a read-only transaction with a
statement timeout:

- PostgreSQL: `SET TRANSACTION READ ONLY` and `SET LOCAL statement_timeout`.
- MySQL/MariaDB: `SET SESSION TRANSACTION READ ONLY` and `max_execution_time`.

Other dialects are refused (no read-only guarantee). The transaction is always rolled
back. The URL is never logged or stored with its password: `display_url` shows
`postgres://user:[REDACTED]@host/db`. A failure is logged by type and yields no tables;
onboarding carries on.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from factory.schemas.project import Column, ForeignKey, Table

log = logging.getLogger(__name__)

SUPPORTED = ("postgresql", "mysql", "mariadb")


def display_url(url: str) -> str:
    """The URL with its password replaced by `[REDACTED]`."""
    parts = urlsplit(url)
    if parts.password is None:
        return url
    user = parts.username or ""
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    return parts._replace(netloc=f"{user}:[REDACTED]@{host}{port}").geturl()


def read_only_statements(dialect: str, timeout_s: float) -> tuple[list[str], bool]:
    """(statements to run first, whether to end the current transaction after them)."""
    timeout_ms = max(1, int(timeout_s * 1000))
    if dialect == "postgresql":
        return ["SET TRANSACTION READ ONLY", f"SET LOCAL statement_timeout = {timeout_ms}"], False
    if dialect in ("mysql", "mariadb"):
        # Session settings apply to the next transaction; commit the implicit one first.
        timeout = (f"SET SESSION max_statement_time = {timeout_s:.3f}" if dialect == "mariadb"
                   else f"SET SESSION max_execution_time = {timeout_ms}")
        return ["SET SESSION TRANSACTION READ ONLY", timeout], True
    raise ValueError(f"no read-only mode known for dialect {dialect!r}")


def _default_engine(url: str) -> Any:
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool

    return create_engine(url, poolclass=NullPool)


def _default_inspector(conn: Any) -> Any:
    from sqlalchemy import inspect

    return inspect(conn)


def read_schema(url: str, *, timeout_s: float = 10.0,
                engine_factory: Callable[[str], Any] | None = None,
                inspector: Callable[[Any], Any] | None = None) -> tuple[str, list[Table]]:
    """(engine name, tables). Never reads rows; never changes anything."""
    shown = display_url(url)
    try:
        engine = (engine_factory or _default_engine)(url)
    except Exception as exc:  # missing driver, bad URL: no live analysis
        log.warning("live database not analysed (%s): %s", shown, type(exc).__name__)
        return "unknown", []
    dialect = engine.dialect.name
    if dialect not in SUPPORTED:
        log.warning("live database refused: dialect %s has no read-only mode here", dialect)
        engine.dispose()
        return dialect, []
    statements, commit_first = read_only_statements(dialect, timeout_s)
    try:
        with engine.connect() as conn:
            try:
                for statement in statements:
                    conn.exec_driver_sql(statement)
                if commit_first:
                    conn.commit()
                tables = _tables((inspector or _default_inspector)(conn))
            finally:
                conn.rollback()
    except Exception as exc:
        log.warning("live database analysis failed (%s): %s", shown, type(exc).__name__)
        return dialect, []
    finally:
        engine.dispose()
    log.info("live database analysed (%s): %d tables", shown, len(tables))
    return dialect, tables


def _tables(inspector: Any) -> list[Table]:
    tables: list[Table] = []
    for name in sorted(inspector.get_table_names()):
        pk = list((inspector.get_pk_constraint(name) or {}).get("constrained_columns") or [])
        unique = {c["column_names"][0] for c in inspector.get_unique_constraints(name)
                  if len(c.get("column_names") or []) == 1}
        indexes = []
        for index in inspector.get_indexes(name):
            if index.get("unique") and len(index.get("column_names") or []) == 1:
                unique.add(index["column_names"][0])
            if index.get("name"):
                indexes.append(index["name"])
        columns = [Column(name=c["name"], type=str(c["type"]).upper(),
                          nullable=bool(c.get("nullable", True)) and c["name"] not in pk,
                          unique=c["name"] in unique)
                   for c in inspector.get_columns(name)]
        fks = [ForeignKey(column=fk["constrained_columns"][0], ref_table=fk["referred_table"],
                          ref_column=(fk.get("referred_columns") or ["id"])[0])
               for fk in inspector.get_foreign_keys(name) if fk.get("constrained_columns")]
        tables.append(Table(name=name, columns=columns, primary_key=pk, foreign_keys=fks,
                            indexes=sorted(indexes)))
    return tables
