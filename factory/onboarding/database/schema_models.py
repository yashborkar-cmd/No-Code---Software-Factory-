"""Prisma schemas, TypeORM entities, JPA entities and Entity Framework models, parsed
statically with regexes over comment-free text. Best effort; never executed."""

from __future__ import annotations

import re

from factory.onboarding.parsers.lexical import mask, match_close
from factory.schemas.project import Column, ForeignKey, Table


def _snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


# ---- Prisma ------------------------------------------------------------------------

_PRISMA_MODEL = re.compile(r"^\s*model\s+(\w+)\s*\{(.*?)^\s*\}", re.MULTILINE | re.DOTALL)
_PRISMA_SCALARS = {"String", "Int", "BigInt", "Float", "Decimal", "Boolean", "DateTime",
                   "Json", "Bytes"}
_PRISMA_PROVIDER = re.compile(r"datasource\s+\w+\s*\{[^}]*provider\s*=\s*\"(\w+)\"", re.DOTALL)


def prisma_engine(text: str) -> str | None:
    m = _PRISMA_PROVIDER.search(text)
    return m.group(1) if m else None


def prisma(text: str) -> list[Table]:
    text = _strip_comments(text)
    models = {m.group(1): m.group(2) for m in _PRISMA_MODEL.finditer(text)}
    names: dict[str, str] = {}
    for model, body in models.items():
        mapped = re.search(r"@@map\(\s*\"([^\"]+)\"", body)
        names[model] = mapped.group(1) if mapped else model
    tables: list[Table] = []
    for model, body in models.items():
        columns: list[Column] = []
        pk: list[str] = []
        fks: list[ForeignKey] = []
        indexes: list[str] = []
        for raw in body.splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("@@id"):
                pk += re.findall(r"\w+", line[line.index("[") + 1:line.index("]")])
                continue
            if line.startswith(("@@index", "@@unique")):
                cols = re.findall(r"\w+", line[line.index("[") + 1:line.index("]")])
                if line.startswith("@@unique") and len(cols) == 1:
                    for column in columns:
                        if column.name == cols[0]:
                            column.unique = True
                indexes.append(f"{names[model]}_{'_'.join(cols)}_idx")
                continue
            if line.startswith("@@"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            field, ftype = parts[0], parts[1]
            base_type = ftype.rstrip("?[]")
            relation = re.search(r"@relation\([^)]*fields:\s*\[([^\]]*)\][^)]*"
                                 r"references:\s*\[([^\]]*)\]", line)
            if relation:
                for local, ref in zip(re.findall(r"\w+", relation.group(1)),
                                      re.findall(r"\w+", relation.group(2)), strict=False):
                    fks.append(ForeignKey(column=local, ref_table=names.get(base_type, base_type),
                                          ref_column=ref))
                continue
            if base_type not in _PRISMA_SCALARS and (base_type in models or ftype.endswith("[]")):
                continue   # relation field: no column of its own
            mapped = re.search(r"@map\(\s*\"([^\"]+)\"", line)
            name = mapped.group(1) if mapped else field
            if "@id" in line:
                pk.append(name)
            columns.append(Column(name=name, type=base_type, nullable=ftype.endswith("?"),
                                  unique="@unique" in line))
        tables.append(Table(name=names[model], columns=columns, primary_key=pk,
                            foreign_keys=fks, indexes=indexes))
    return tables


# ---- JPA (Java) and TypeORM (TypeScript): annotated fields --------------------------

_JAVA_PRIMITIVES = {"int", "long", "double", "float", "boolean", "short", "byte", "char"}
_ANNOTATION = re.compile(r"@(\w+)(\s*\((?:[^()]|\([^()]*\))*\))?")
_JAVA_FIELD = re.compile(r"^\s*((?:@\w+(?:\s*\((?:[^()]|\([^()]*\))*\))?\s*)*)"
                         r"(?:(?:private|protected|public|static|final|transient)\s+)*"
                         r"([\w.<>,\s\[\]?]+?)\s+(\w+)\s*(?:=[^;]*)?;", re.MULTILINE)
_ENTITY_CLASS = re.compile(r"((?:@\w+(?:\s*\((?:[^()]|\([^()]*\))*\))?\s*)+)"
                           r"(?:public\s+|export\s+|abstract\s+|final\s+)*class\s+(\w+)[^{]*\{")


def _arg(args: str, key: str) -> str | None:
    m = re.search(rf"\b{key}\s*[:=]\s*[\"']([^\"']+)[\"']", args or "")
    return m.group(1) if m else None


def _flag(args: str, key: str) -> bool | None:
    m = re.search(rf"\b{key}\s*[:=]\s*(true|false)", args or "")
    return None if m is None else m.group(1) == "true"


def _entities(text: str, language: str, marker: str) -> list[tuple[str, dict, str]]:
    """(class name, {annotation: args}, class body) for classes annotated with `marker`."""
    masked = mask(text, language)
    found = []
    for m in _ENTITY_CLASS.finditer(masked):
        annotations = {a.group(1): a.group(2) or ""
                       for a in _ANNOTATION.finditer(text[m.start(1):m.end(1)])}
        if marker not in annotations:
            continue
        open_at = m.end() - 1
        close = match_close(masked, open_at, "{", "}")
        found.append((m.group(2), annotations, text[open_at + 1:close]))
    return found


def jpa(files: dict[str, str]) -> list[Table]:
    entities = []
    for text in files.values():
        entities += _entities(_strip_comments(text), "java", "Entity")
    table_of = {name: (_arg(ann.get("Table", ""), "name") or _snake(name))
                for name, ann, _ in entities}
    tables: list[Table] = []
    for name, _, body in entities:
        columns, pk, fks = [], [], []
        depth_body = _top_level(body, "java")
        for m in _JAVA_FIELD.finditer(depth_body):
            annotations = {a.group(1): a.group(2) or "" for a in _ANNOTATION.finditer(m.group(1))}
            ftype, field = m.group(2).strip().split()[-1], m.group(3)
            if "static" in m.group(0).split(field)[0] or any(
                    k in annotations for k in ("Transient", "OneToMany", "ManyToMany")):
                continue
            col_args = annotations.get("Column", "") + annotations.get("JoinColumn", "")
            relation = "ManyToOne" in annotations or "OneToOne" in annotations
            column_name = _arg(col_args, "name") or (
                f"{_snake(field)}_id" if relation else _snake(field))
            nullable = _flag(col_args, "nullable")
            if nullable is None:
                nullable = ftype not in _JAVA_PRIMITIVES
            if "Id" in annotations:
                pk.append(column_name)
                nullable = False
            if relation:
                ref_table = table_of.get(ftype, _snake(ftype))
                fks.append(ForeignKey(column=column_name, ref_table=ref_table, ref_column="id"))
            columns.append(Column(name=column_name, type=ftype, nullable=nullable,
                                  unique=bool(_flag(col_args, "unique"))))
        tables.append(Table(name=table_of[name], columns=columns, primary_key=pk,
                            foreign_keys=fks))
    return tables


def _top_level(body: str, language: str) -> str:
    """The class body with nested blocks (method bodies) blanked out."""
    masked = mask(body, language)
    out, depth, parens = [], 0, 0
    for ch, orig in zip(masked, body, strict=True):
        if ch == "(":
            parens += 1
        elif ch == ")":
            parens = max(0, parens - 1)
        block = parens == 0   # braces inside parentheses are object literals, not blocks
        if ch == "{" and block:
            depth += 1
        out.append(orig if depth == 0 or orig == "\n" else " ")
        if ch == "}" and block:
            depth = max(0, depth - 1)
    return "".join(out)


_TS_FIELD = re.compile(r"((?:@\w+(?:\s*\((?:[^()]|\([^()]*\))*\))?\s*)+)(\w+)\s*[!?]?\s*:\s*"
                       r"([\w\[\]<>| ]+?)\s*[;=\n]")


def typeorm(files: dict[str, str]) -> list[Table]:
    entities = []
    for text in files.values():
        entities += _entities(_strip_comments(text), "typescript", "Entity")
    table_of = {name: (_first_string(ann.get("Entity", "")) or _arg(ann.get("Entity", ""), "name")
                       or _snake(name)) for name, ann, _ in entities}
    tables: list[Table] = []
    for name, _, body in entities:
        columns, pk, fks = [], [], []
        for m in _TS_FIELD.finditer(_top_level(body, "typescript")):
            annotations = {a.group(1): a.group(2) or "" for a in _ANNOTATION.finditer(m.group(1))}
            field, ftype = m.group(2), m.group(3).strip()
            if not ({"Column", "PrimaryColumn", "PrimaryGeneratedColumn", "ManyToOne",
                     "OneToOne"} & annotations.keys()):
                continue
            args = " ".join(annotations.values())
            if "ManyToOne" in annotations or "OneToOne" in annotations:
                column_name = _arg(annotations.get("JoinColumn", ""), "name") or f"{field}Id"
                fks.append(ForeignKey(column=column_name, ref_table=table_of.get(
                    ftype, _snake(ftype)), ref_column="id"))
            else:
                column_name = _arg(args, "name") or field
            primary = "PrimaryColumn" in annotations or "PrimaryGeneratedColumn" in annotations
            if primary:
                pk.append(column_name)
            columns.append(Column(name=column_name, type=ftype,
                                  nullable=bool(_flag(args, "nullable")) and not primary,
                                  unique=bool(_flag(args, "unique"))))
        tables.append(Table(name=table_of[name], columns=columns, primary_key=pk,
                            foreign_keys=fks))
    return tables


def _first_string(args: str) -> str | None:
    m = re.match(r"\s*\(\s*[\"']([^\"']+)[\"']", args or "")
    return m.group(1) if m else None


# ---- Entity Framework (C#) ---------------------------------------------------------

_DBSET = re.compile(r"\bDbSet<\s*(\w+)\s*>\s+(\w+)")
_CS_CLASS = re.compile(r"((?:\[[^\]]*\]\s*)*)(?:public\s+|internal\s+|sealed\s+|partial\s+)*"
                       r"class\s+(\w+)[^{]*\{")
_CS_PROP = re.compile(r"((?:\[[^\]]*\]\s*)*)public\s+(?:virtual\s+|required\s+)*"
                      r"([\w.<>?,\[\] ]+?)\s+(\w+)\s*\{\s*get;")
_CS_VALUE_TYPES = {"int", "long", "short", "byte", "bool", "decimal", "double", "float",
                   "DateTime", "DateTimeOffset", "Guid", "TimeSpan", "DateOnly", "TimeOnly"}


def entity_framework(files: dict[str, str]) -> list[Table]:
    sets: dict[str, str] = {}
    classes: dict[str, tuple[str, str]] = {}
    for text in files.values():
        clean = _strip_comments(text)
        sets.update({entity: prop for entity, prop in _DBSET.findall(clean)})
        masked = mask(clean, "csharp")
        for m in _CS_CLASS.finditer(masked):
            close = match_close(masked, m.end() - 1, "{", "}")
            classes[m.group(2)] = (clean[m.start(1):m.end(1)], clean[m.end():close])
    tables: list[Table] = []
    for entity, prop in sets.items():
        if entity not in classes:
            continue
        attrs, body = classes[entity]
        table_attr = re.search(r"\[Table\(\s*\"([^\"]+)\"", attrs)
        columns, pk, fks = [], [], []
        props = [(a, t.strip(), n) for a, t, n in _CS_PROP.findall(body)]
        navigations = {n: t.rstrip("?") for _, t, n in props if t.rstrip("?") in sets}
        for attr, ptype, name in props:
            base = ptype.rstrip("?")
            if base in sets or base.startswith(("ICollection<", "List<", "IEnumerable<")):
                continue
            nullable = ptype.endswith("?") or (base not in _CS_VALUE_TYPES and "[Required]"
                                               not in attr)
            if "[Key]" in attr or name in ("Id", f"{entity}Id"):
                pk.append(name)
                nullable = False
            for nav, nav_type in navigations.items():
                if name == f"{nav}Id":
                    fks.append(ForeignKey(column=name, ref_table=sets[nav_type],
                                          ref_column="Id"))
            columns.append(Column(name=name, type=base, nullable=nullable))
        tables.append(Table(name=table_attr.group(1) if table_attr else prop, columns=columns,
                            primary_key=pk[:1], foreign_keys=fks))
    return tables
