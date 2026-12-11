"""Compact schema text for prompts, and drift between two schemas.

Digest: one table per line, for example `users(id PK, email UQ, dept_id FK→departments.id)`.
Redacted before use (names could hide connection strings in odd schemas).
"""

from __future__ import annotations

from factory.core.redaction import redact
from factory.schemas.project import Table

MAX_COLUMNS_PER_LINE = 24


def table_line(table: Table) -> str:
    fks = {fk.column: fk for fk in table.foreign_keys}
    parts: list[str] = []
    for column in table.columns[:MAX_COLUMNS_PER_LINE]:
        marks: list[str] = []
        if column.name in table.primary_key:
            marks.append("PK")
        if column.unique:
            marks.append("UQ")
        if column.name in fks:
            fk = fks[column.name]
            marks.append(f"FK→{fk.ref_table}.{fk.ref_column}")
        parts.append(" ".join([column.name, *marks]))
    if len(table.columns) > MAX_COLUMNS_PER_LINE:
        parts.append(f"+{len(table.columns) - MAX_COLUMNS_PER_LINE} more")
    return f"{table.name}({', '.join(parts)})"


def digest(tables: list[Table]) -> str:
    text = "\n".join(table_line(t) for t in sorted(tables, key=lambda t: t.name))
    return redact(text, "database").text


def drift(models: list[Table], database: list[Table]) -> list[str]:
    """Differences between model-derived and database-derived schemas (names compared
    case-insensitively)."""
    by_model = {t.name.lower(): t for t in models}
    by_db = {t.name.lower(): t for t in database}
    notes: list[str] = []
    for name in sorted(by_model.keys() - by_db.keys()):
        notes.append(f"table {by_model[name].name} in models but not in database")
    for name in sorted(by_db.keys() - by_model.keys()):
        notes.append(f"table {by_db[name].name} in database but not in models")
    for name in sorted(by_model.keys() & by_db.keys()):
        model_cols = {c.name.lower() for c in by_model[name].columns}
        db_cols = {c.name.lower() for c in by_db[name].columns}
        table = by_db[name].name
        notes += [f"column {table}.{c} in models but not in database"
                  for c in sorted(model_cols - db_cols)]
        notes += [f"column {table}.{c} in database but not in models"
                  for c in sorted(db_cols - model_cols)]
    return notes
