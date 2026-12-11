"""Database analysis: schema only, never rows.

In order, stopping at the first that yields tables: SQLite files in the repository,
schema files, then (flag `live_database` and `DATABASE_URL_READONLY`) a live database.
`drift` lists differences between model-derived and database-derived schemas.
"""

from __future__ import annotations

import logging
from pathlib import Path

from factory.core.policy import Features
from factory.onboarding.database import digest as digest_mod
from factory.onboarding.database import sqlite_file
from factory.onboarding.database.schema_files import scan_schema_files
from factory.schemas.project import DatabaseProfile, Table

log = logging.getLogger(__name__)


def analyse_database(base: Path, *, features: Features | None = None,
                     live_url: str | None = None, live_timeout_s: float = 10.0
                     ) -> DatabaseProfile | None:
    """The project's database schema, or None when nothing was found."""
    base = Path(base)
    features = features or Features()
    models = scan_schema_files(base)
    db_tables: list[Table] = []
    for relative in sqlite_file.find_files(base):
        db_tables += [t for t in sqlite_file.read_schema(base / relative)
                      if t.name.lower() not in {x.name.lower() for x in db_tables}]
    if db_tables:
        return _profile("sqlite", "sqlite_file", db_tables, models.tables)
    if models.tables:
        return _profile(models.engine or "unknown", "schema_files", models.tables, [])
    if features.live_database:
        if live_url is None:
            from factory.core.settings import get_settings

            secret = get_settings().database_url_readonly
            live_url = secret.get_secret_value() if secret else None
        if live_url:
            from factory.onboarding.database import live

            engine, tables = live.read_schema(live_url, timeout_s=live_timeout_s)
            if tables:
                return _profile(engine, "live", tables, models.tables)
    return None


def _profile(engine: str, source: str, tables: list[Table], models: list[Table]
             ) -> DatabaseProfile:
    drift = digest_mod.drift(models, tables) if models and source != "schema_files" else []
    return DatabaseProfile(engine=engine, source=source, tables=tables, drift=drift,
                           digest=digest_mod.digest(tables))
