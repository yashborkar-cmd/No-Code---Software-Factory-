"""Schema of SQLite database files found in the repository.

Opened read-only (`mode=ro` URI, `query_only`), and an authorizer denies reading any
table other than `sqlite_master`, so row data cannot be read even by mistake. Only
`PRAGMA` and `sqlite_master` queries run.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path

from factory.onboarding.files import ANALYSIS_SKIP_DIRS, walk
from factory.schemas.project import Column, ForeignKey, Table

log = logging.getLogger(__name__)

SUFFIXES = (".db", ".sqlite", ".sqlite3")
_SCHEMA_TABLES = {"sqlite_master", "sqlite_schema", "sqlite_temp_master"}


def find_files(base: Path) -> list[str]:
    return [e.relative for e in walk(base, skip_dirs=ANALYSIS_SKIP_DIRS, skip_env=True)
            if e.relative.lower().endswith(SUFFIXES)]


def _authorizer(action: int, arg1: str | None, *_: object) -> int:
    if action == sqlite3.SQLITE_READ and (arg1 or "").lower() not in _SCHEMA_TABLES:
        return sqlite3.SQLITE_DENY
    if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
                  sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_DROP_TABLE,
                  sqlite3.SQLITE_ATTACH):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def open_readonly(path: Path, trace: Callable[[str], None] | None = None) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    if trace is not None:
        conn.set_trace_callback(trace)
    conn.execute("PRAGMA query_only = ON")
    conn.set_authorizer(_authorizer)
    return conn


def read_schema(path: Path, trace: Callable[[str], None] | None = None) -> list[Table]:
    """Tables, columns, keys and indexes of one SQLite file. Never reads rows."""
    try:
        conn = open_readonly(path, trace)
    except sqlite3.Error as exc:
        log.warning("cannot open sqlite file %s: %s", Path(path).name, type(exc).__name__)
        return []
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return [_table(conn, name) for name in names]
    except sqlite3.DatabaseError as exc:   # not a SQLite file
        log.warning("not a readable sqlite file %s: %s", Path(path).name, type(exc).__name__)
        return []
    finally:
        conn.close()


def _table(conn: sqlite3.Connection, name: str) -> Table:
    info = conn.execute(f"PRAGMA table_info({_quote(name)})").fetchall()
    unique_cols: set[str] = set()
    indexes: list[str] = []
    for row in conn.execute(f"PRAGMA index_list({_quote(name)})").fetchall():
        index_name, is_unique, origin = row[1], row[2], row[3]
        cols = [c[2] for c in conn.execute(f"PRAGMA index_info({_quote(index_name)})")]
        if is_unique and len(cols) == 1 and origin != "pk":
            unique_cols.add(cols[0])
        if origin == "c":
            indexes.append(index_name)
    pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
    columns = [Column(name=r[1], type=(r[2] or "").upper(), nullable=not r[3] and r[1] not in pk,
                      unique=r[1] in unique_cols) for r in info]
    fks = [ForeignKey(column=r[3], ref_table=r[2], ref_column=r[4] or "id")
           for r in conn.execute(f"PRAGMA foreign_key_list({_quote(name)})").fetchall()]
    return Table(name=name, columns=columns, primary_key=pk, foreign_keys=fks,
                 indexes=sorted(indexes))
