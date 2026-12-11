"""SQLAlchemy and Django models, parsed with Python's `ast` (nothing is imported or run)."""

from __future__ import annotations

import ast
import re

from factory.schemas.project import Column, ForeignKey, Table


def _const(node: ast.AST | None) -> object:
    return node.value if isinstance(node, ast.Constant) else None


def _kw(call: ast.Call, name: str) -> object:
    for keyword in call.keywords:
        if keyword.arg == name:
            return _const(keyword.value)
    return None


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


# ---- SQLAlchemy --------------------------------------------------------------------


def _sqlalchemy_column(name: str, call: ast.Call, annotation: ast.AST | None
                       ) -> tuple[Column, bool, ForeignKey | None, bool]:
    col_type = ""
    fk: ForeignKey | None = None
    for arg in call.args:
        callee = _call_name(arg)
        if callee == "ForeignKey" and isinstance(arg, ast.Call) and arg.args:
            target = _const(arg.args[0])
            if isinstance(target, str) and "." in target:
                table, column = target.rsplit(".", 1)
                fk = ForeignKey(column=name, ref_table=table, ref_column=column)
        elif isinstance(arg, ast.Constant) and isinstance(arg.value, str) and not col_type:
            name = arg.value   # Column("db_name", Integer)
        elif callee and not col_type:
            col_type = callee
    if not col_type and annotation is not None:
        col_type = ast.unparse(annotation).replace("Mapped[", "").rstrip("]")
    if fk is not None:
        fk = ForeignKey(column=name, ref_table=fk.ref_table, ref_column=fk.ref_column)
    primary = bool(_kw(call, "primary_key"))
    nullable = _kw(call, "nullable")
    if nullable is None:
        optional = annotation is not None and ("Optional[" in ast.unparse(annotation)
                                               or "None" in ast.unparse(annotation))
        nullable = (not primary) if annotation is None else optional
    column = Column(name=name, type=col_type.upper(), nullable=bool(nullable) and not primary,
                    unique=bool(_kw(call, "unique")))
    return column, primary, fk, bool(_kw(call, "index"))


def sqlalchemy(text: str) -> list[Table]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    tables: list[Table] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        table_name = None
        columns: list[Column] = []
        pk: list[str] = []
        fks: list[ForeignKey] = []
        indexes: list[str] = []
        for stmt in node.body:
            target = annotation = value = None
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target, value = stmt.targets[0], stmt.value
            elif isinstance(stmt, ast.AnnAssign):
                target, value, annotation = stmt.target, stmt.value, stmt.annotation
            if not isinstance(target, ast.Name):
                continue
            if target.id == "__tablename__":
                table_name = _const(value) if isinstance(_const(value), str) else None
                continue
            if isinstance(value, ast.Call) and _call_name(value) in ("Column", "mapped_column"):
                column, primary, fk, indexed = _sqlalchemy_column(target.id, value, annotation)
                columns.append(column)
                if primary:
                    pk.append(column.name)
                if fk:
                    fks.append(fk)
                if indexed:
                    indexes.append(f"ix_{table_name or node.name}_{column.name}")
        if table_name and columns:
            tables.append(Table(name=table_name, columns=columns, primary_key=pk,
                                foreign_keys=fks, indexes=indexes))
    return tables


# ---- Django ------------------------------------------------------------------------

_DJANGO_RELATIONS = {"ForeignKey", "OneToOneField"}
_DJANGO_SKIP = {"ManyToManyField", "GenericForeignKey", "GenericRelation"}


def _is_django_model(node: ast.ClassDef) -> bool:
    return any(ast.unparse(base).endswith("models.Model") or ast.unparse(base) == "Model"
               for base in node.bases)


def django(text: str, app_label: str) -> list[Table]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    models = [n for n in tree.body if isinstance(n, ast.ClassDef) and _is_django_model(n)]
    names = {m.name: _django_table(m, app_label) for m in models}
    tables: list[Table] = []
    for model in models:
        columns: list[Column] = []
        pk: list[str] = []
        fks: list[ForeignKey] = []
        for stmt in model.body:
            if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and isinstance(stmt.value, ast.Call)):
                continue
            field, call = stmt.targets[0].id, stmt.value
            kind = _call_name(call)
            if not kind.endswith(("Field", "Key")) or kind in _DJANGO_SKIP:
                continue
            column_name = field
            if kind in _DJANGO_RELATIONS:
                column_name = f"{field}_id"
                target = call.args[0] if call.args else None
                ref = _const(target) if isinstance(target, ast.Constant) else (
                    _call_name(target) if target is not None else "")
                ref_name = str(ref).rsplit(".", 1)[-1]
                fks.append(ForeignKey(column=column_name,
                                      ref_table=names.get(ref_name, f"{app_label}_{ref_name}"
                                                          .lower()), ref_column="id"))
            primary = bool(_kw(call, "primary_key"))
            if primary:
                pk.append(column_name)
            columns.append(Column(name=column_name, type=kind,
                                  nullable=bool(_kw(call, "null")) and not primary,
                                  unique=bool(_kw(call, "unique")) or kind == "OneToOneField"))
        if not pk:
            columns.insert(0, Column(name="id", type="AutoField", nullable=False))
            pk = ["id"]
        tables.append(Table(name=names[model.name], columns=columns, primary_key=pk,
                            foreign_keys=fks))
    return tables


def _django_table(model: ast.ClassDef, app_label: str) -> str:
    for stmt in model.body:
        if isinstance(stmt, ast.ClassDef) and stmt.name == "Meta":
            for inner in stmt.body:
                if (isinstance(inner, ast.Assign) and isinstance(inner.targets[0], ast.Name)
                        and inner.targets[0].id == "db_table"
                        and isinstance(_const(inner.value), str)):
                    return str(_const(inner.value))
    return f"{app_label}_{model.name.lower()}"
