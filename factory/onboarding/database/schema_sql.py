"""SQL DDL files (`*.sql`, Flyway and Liquibase SQL migrations), parsed statically."""

from __future__ import annotations

import re

from factory.schemas.project import Column, ForeignKey, Table

_CREATE = re.compile(r"\bCREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"
                     r"(?P<name>[\w.\"`\[\]]+)\s*\(", re.IGNORECASE)
_INDEX = re.compile(r"\bCREATE\s+(?P<unique>UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?"
                    r"(?P<name>[\w.\"`\[\]]+)\s+ON\s+(?P<table>[\w.\"`\[\]]+)\s*\((?P<cols>[^)]*)\)",
                    re.IGNORECASE)
_REFERENCES = re.compile(r"\bREFERENCES\s+(?P<table>[\w.\"`\[\]]+)\s*(?:\((?P<col>[^)]*)\))?",
                         re.IGNORECASE)
_CONSTRAINT_PREFIX = re.compile(r"^CONSTRAINT\s+[\w\"`\[\]]+\s+", re.IGNORECASE)
_LINE_COMMENT = re.compile(r"--[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def _ident(raw: str) -> str:
    name = raw.strip().split(".")[-1]
    return name.strip("\"`[]")


def _split_top(body: str) -> list[str]:
    parts, depth, current = [], 0, []
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    if "".join(current).strip():
        parts.append("".join(current).strip())
    return parts


def _cols(raw: str) -> list[str]:
    return [_ident(c.split()[0]) for c in raw.split(",") if c.strip()]


def _body(text: str, open_at: int) -> str:
    depth = 0
    for k in range(open_at, len(text)):
        if text[k] == "(":
            depth += 1
        elif text[k] == ")":
            depth -= 1
            if depth == 0:
                return text[open_at + 1:k]
    return text[open_at + 1:]


def parse(text: str) -> list[Table]:
    text = _BLOCK_COMMENT.sub(" ", _LINE_COMMENT.sub("", text))
    text = re.sub(r"'(?:[^']|'')*'", "''", text)   # defaults and literals never matter
    tables: dict[str, Table] = {}
    for m in _CREATE.finditer(text):
        name = _ident(m.group("name"))
        columns: list[Column] = []
        pk: list[str] = []
        fks: list[ForeignKey] = []
        unique: set[str] = set()
        for part in _split_top(_body(text, m.end() - 1)):
            clause = _CONSTRAINT_PREFIX.sub("", part)
            upper = clause.upper()
            if upper.startswith("PRIMARY KEY"):
                pk += _cols(clause[clause.index("(") + 1:clause.rindex(")")])
            elif upper.startswith("FOREIGN KEY"):
                local = _cols(clause[clause.index("(") + 1:clause.index(")")])
                ref = _REFERENCES.search(clause)
                if ref and local:
                    ref_cols = _cols(ref.group("col") or "id")
                    fks.append(ForeignKey(column=local[0], ref_table=_ident(ref.group("table")),
                                          ref_column=ref_cols[0] if ref_cols else "id"))
            elif upper.startswith("UNIQUE"):
                cols = _cols(clause[clause.index("(") + 1:clause.rindex(")")]) \
                    if "(" in clause else []
                if len(cols) == 1:
                    unique.add(cols[0])
            elif upper.startswith(("CHECK", "INDEX", "KEY ", "EXCLUDE")):
                continue
            else:
                tokens = clause.split()
                if not tokens:
                    continue
                col = _ident(tokens[0])
                col_type = tokens[1].upper() if len(tokens) > 1 and tokens[1].upper() not in (
                    "PRIMARY", "NOT", "NULL", "UNIQUE", "REFERENCES", "DEFAULT") else ""
                is_pk = "PRIMARY KEY" in upper
                if is_pk:
                    pk.append(col)
                if "UNIQUE" in upper:
                    unique.add(col)
                ref = _REFERENCES.search(clause)
                if ref:
                    ref_cols = _cols(ref.group("col") or "id")
                    fks.append(ForeignKey(column=col, ref_table=_ident(ref.group("table")),
                                          ref_column=ref_cols[0] if ref_cols else "id"))
                columns.append(Column(name=col, type=re.sub(r"\(.*", "", col_type),
                                      nullable=not ("NOT NULL" in upper or is_pk)))
        for column in columns:
            if column.name in pk:
                column.nullable = False
            column.unique = column.name in unique
        tables[name.lower()] = Table(name=name, columns=columns, primary_key=pk,
                                     foreign_keys=fks)
    for m in _INDEX.finditer(text):
        table = tables.get(_ident(m.group("table")).lower())
        if table is None:
            continue
        cols = _cols(m.group("cols"))
        table.indexes.append(_ident(m.group("name")))
        if m.group("unique") and len(cols) == 1:
            for column in table.columns:
                if column.name == cols[0]:
                    column.unique = True
    return list(tables.values())
