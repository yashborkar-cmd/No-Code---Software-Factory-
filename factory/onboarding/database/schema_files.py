"""Schema files: SQL DDL, SQLAlchemy, Django, Prisma, TypeORM, JPA and Entity Framework.

Parsed statically (AST or regex), best effort. Each table records the parser it came
from in `sources`. Sequelize models are not parsed.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from factory.onboarding.database import schema_models, schema_python, schema_sql
from factory.onboarding.files import ANALYSIS_SKIP_DIRS, read_text, walk
from factory.schemas.project import Table

log = logging.getLogger(__name__)

MAX_SCHEMA_FILE_BYTES = 512 * 1024
_ENGINES = [
    (re.compile(r"postgres|npgsql|psycopg", re.I), "postgresql"),
    (re.compile(r"mysql|mariadb", re.I), "mysql"),
    (re.compile(r"sqlserver|mssql|UseSqlServer", re.I), "sqlserver"),
    (re.compile(r"sqlite", re.I), "sqlite"),
    (re.compile(r"oracle", re.I), "oracle"),
]
_ENGINE_FILES = re.compile(r"(^|/)(application[\w-]*\.(properties|ya?ml)|appsettings[\w.]*\.json|"
                           r"settings\.py|database\.py|db\.py|config\.py|[\w-]+\.csproj|"
                           r"docker-compose[\w.-]*\.ya?ml|ormconfig\.\w+|data-source\.ts)$")


@dataclass
class SchemaScan:
    tables: list[Table] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)    # table name -> parser
    engine: str | None = None


def _add(scan: SchemaScan, tables: list[Table], source: str) -> None:
    for table in tables:
        if table.name.lower() in (t.name.lower() for t in scan.tables):
            continue   # first definition wins (migrations repeat tables)
        scan.tables.append(table)
        scan.sources[table.name] = source


def scan_schema_files(base: Path) -> SchemaScan:
    scan = SchemaScan()
    by_kind: dict[str, dict[str, str]] = {"java": {}, "ts": {}, "cs": {}}
    engine_hints: list[str] = []
    for entry in walk(base, skip_dirs=ANALYSIS_SKIP_DIRS, skip_env=True):
        rel = entry.relative
        if entry.size > MAX_SCHEMA_FILE_BYTES:
            continue
        lower = rel.lower()
        if _ENGINE_FILES.search(lower):
            engine_hints.append(read_text(base / rel))
        if lower.endswith(".sql"):
            _add(scan, schema_sql.parse(read_text(base / rel)), "sql")
        elif lower.endswith(".prisma"):
            text = read_text(base / rel)
            scan.engine = scan.engine or schema_models.prisma_engine(text)
            _add(scan, schema_models.prisma(text), "prisma")
        elif lower.endswith(".py"):
            text = read_text(base / rel)
            if "__tablename__" in text:
                _add(scan, schema_python.sqlalchemy(text), "sqlalchemy")
            if "models.Model" in text and lower.rsplit("/", 1)[-1] == "models.py":
                label = rel.rsplit("/", 2)[-2] if "/" in rel else "app"
                _add(scan, schema_python.django(text, label), "django")
        elif lower.endswith(".java"):
            text = read_text(base / rel)
            if "@Entity" in text:
                by_kind["java"][rel] = text
        elif lower.endswith((".ts", ".js")):
            text = read_text(base / rel)
            if "@Entity" in text:
                by_kind["ts"][rel] = text
        elif lower.endswith(".cs"):
            text = read_text(base / rel)
            if "DbSet<" in text or "class " in text:
                by_kind["cs"][rel] = text
    if by_kind["java"]:
        _add(scan, schema_models.jpa(by_kind["java"]), "jpa")
    if by_kind["ts"]:
        _add(scan, schema_models.typeorm(by_kind["ts"]), "typeorm")
    if any("DbSet<" in t for t in by_kind["cs"].values()):
        _add(scan, schema_models.entity_framework(by_kind["cs"]), "entity_framework")
    if scan.engine is None:
        scan.engine = guess_engine("\n".join(engine_hints))
    return scan


def guess_engine(text: str) -> str | None:
    for pattern, name in _ENGINES:
        if pattern.search(text):
            return name
    return None
