"""T03-11: SQLite files and schema files, digest, drift; no row data read (AC-M03-08)."""

from __future__ import annotations

import sqlite3

import pytest

from factory.onboarding.database import analyse_database, sqlite_file
from factory.onboarding.database.digest import digest, drift
from factory.onboarding.database.schema_files import scan_schema_files

from .conftest import REPOS, tree_digest

DDL = """
CREATE TABLE departments (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE employees (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    dept_id INTEGER NOT NULL REFERENCES departments(id),
    nickname TEXT
);
CREATE INDEX ix_employees_dept ON employees(dept_id);
INSERT INTO departments VALUES (1, 'ROW-DATA-MARKER');
INSERT INTO employees VALUES (1, 'row-marker@example.invalid', 1, 'secret-row');
"""


@pytest.fixture
def sqlite_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "data").mkdir(parents=True)
    conn = sqlite3.connect(repo / "data" / "app.sqlite3")
    conn.executescript(DDL)
    conn.commit()
    conn.close()
    return repo


def _table(profile, name):
    return next(t for t in profile.tables if t.name == name)


def test_ac_m03_08_sqlite_file_tables_and_keys(sqlite_repo):
    before = tree_digest(sqlite_repo)
    profile = analyse_database(sqlite_repo)
    assert (profile.engine, profile.source) == ("sqlite", "sqlite_file")
    employees = _table(profile, "employees")
    assert employees.primary_key == ["id"]
    assert [(c.name, c.nullable, c.unique) for c in employees.columns] == [
        ("id", False, False), ("email", False, True), ("dept_id", False, False),
        ("nickname", True, False)]
    assert [(f.column, f.ref_table, f.ref_column) for f in employees.foreign_keys] == [
        ("dept_id", "departments", "id")]
    assert employees.indexes == ["ix_employees_dept"]
    assert profile.digest == ("departments(id PK, name UQ)\n"
                              "employees(id PK, email UQ, dept_id FK→departments.id, nickname)")
    assert tree_digest(sqlite_repo) == before   # the file is not changed


def test_ac_m03_08_no_row_data_read(sqlite_repo, monkeypatch):
    statements: list[str] = []
    original = sqlite_file.open_readonly
    monkeypatch.setattr(sqlite_file, "open_readonly",
                        lambda path, trace=None: original(path, statements.append))
    profile = analyse_database(sqlite_repo)
    assert statements, "the spy saw no queries"
    for statement in statements:
        text = " ".join(statement.split()).upper()
        assert text.startswith("PRAGMA") or "FROM SQLITE_MASTER" in text, statement
    dumped = profile.model_dump_json()
    for marker in ("ROW-DATA-MARKER", "row-marker@example.invalid", "secret-row"):
        assert marker not in dumped


def test_ac_m03_08_authorizer_denies_rows_and_writes(sqlite_repo):
    conn = sqlite_file.open_readonly(sqlite_repo / "data" / "app.sqlite3")
    try:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("SELECT * FROM employees").fetchall()
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM employees")
        assert conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] >= 2
    finally:
        conn.close()


def test_not_a_sqlite_file_is_skipped(tmp_path):
    (tmp_path / "fake.db").write_bytes(b"not a database at all" * 50)
    assert analyse_database(tmp_path) is None


def test_ac_m03_08_sqlalchemy_sample():
    profile = analyse_database(REPOS / "python_fastapi")
    assert profile.source == "schema_files"
    assert profile.digest == (
        "departments(id PK, name UQ)\n"
        "employees(id PK, email UQ, dept_id FK→departments.id)\n"
        "leave_requests(id PK, employee_id FK→employees.id, start, end, status)")
    leave = _table(profile, "leave_requests")
    assert [c.nullable for c in leave.columns] == [False, False, False, False, True]
    assert leave.indexes == ["ix_leave_requests_employee_id"]


def test_ac_m03_08_prisma_sample():
    profile = analyse_database(REPOS / "node_express")
    assert profile.engine == "postgresql"
    assert profile.digest == ("Order(id PK, total, createdAt, userId FK→User.id)\n"
                              "User(id PK, email UQ, name)")
    user = _table(profile, "User")
    assert [(c.name, c.nullable) for c in user.columns] == [
        ("id", False), ("email", False), ("name", True)]
    assert _table(profile, "Order").indexes == ["Order_userId_idx"]


def test_ac_m03_08_jpa_sample():
    profile = analyse_database(REPOS / "java_spring")
    assert profile.digest == (
        "categories(id PK, name UQ)\n"
        "products(id PK, sku UQ, price, description, category_id FK→categories.id)")
    products = _table(profile, "products")
    assert {c.name: c.nullable for c in products.columns} == {
        "id": False, "sku": False, "price": False, "description": True, "category_id": False}


def test_entity_framework_sample():
    profile = analyse_database(REPOS / "csharp_aspnet")
    assert profile.engine == "sqlite"
    assert profile.digest == ("Items(Id PK, Name, Stock, WarehouseId FK→Warehouses.Id)\n"
                              "Warehouses(Id PK, City)")


def test_sql_ddl_composite_keys_and_constraints(tmp_path):
    (tmp_path / "V1__init.sql").write_text("""
        -- comment with CREATE TABLE ignored (x int);
        CREATE TABLE IF NOT EXISTS "public"."orders" (
            id BIGSERIAL,
            code VARCHAR(20) NOT NULL DEFAULT 'a,b(',
            customer_id INT,
            CONSTRAINT pk_orders PRIMARY KEY (id),
            CONSTRAINT fk_cust FOREIGN KEY (customer_id) REFERENCES customers (id),
            UNIQUE (code)
        );
        CREATE TABLE order_items (order_id INT, line INT, PRIMARY KEY (order_id, line));
        CREATE UNIQUE INDEX ux_items ON order_items (line);
    """, encoding="utf-8")
    tables = {t.name: t for t in scan_schema_files(tmp_path).tables}
    assert digest(list(tables.values())) == (
        "order_items(order_id PK, line PK UQ)\n"
        "orders(id PK, code UQ, customer_id FK→customers.id)")
    assert tables["orders"].columns[1].type == "VARCHAR"
    assert tables["order_items"].indexes == ["ux_items"]


def test_sqlalchemy_2_mapped_column(tmp_path):
    (tmp_path / "models.py").write_text(
        "from typing import Optional\n"
        "class User(Base):\n    __tablename__ = 'users'\n"
        "    id: Mapped[int] = mapped_column(primary_key=True)\n"
        "    bio: Mapped[Optional[str]] = mapped_column(String(200))\n"
        "    team_id: Mapped[int] = mapped_column(ForeignKey('teams.id'))\n", encoding="utf-8")
    [table] = scan_schema_files(tmp_path).tables
    assert [(c.name, c.nullable) for c in table.columns] == [
        ("id", False), ("bio", True), ("team_id", False)]
    assert digest([table]) == "users(id PK, bio, team_id FK→teams.id)"


def test_django_models(tmp_path):
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "models.py").write_text(
        "from django.db import models\n"
        "class Customer(models.Model):\n    email = models.EmailField(unique=True)\n"
        "class Order(models.Model):\n"
        "    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)\n"
        "    note = models.TextField(null=True)\n"
        "    class Meta:\n        db_table = 'orders'\n", encoding="utf-8")
    tables = scan_schema_files(tmp_path).tables
    assert digest(tables) == ("orders(id PK, customer_id FK→shop_customer.id, note)\n"
                              "shop_customer(id PK, email UQ)")


def test_typeorm_entities(tmp_path):
    (tmp_path / "user.entity.ts").write_text(
        "@Entity('users')\nexport class User {\n"
        "  @PrimaryGeneratedColumn()\n  id: number;\n"
        "  @Column({ unique: true })\n  email: string;\n"
        "  @ManyToOne(() => Team)\n  @JoinColumn({ name: 'team_id' })\n  team: Team;\n}\n"
        "@Entity()\nexport class Team {\n  @PrimaryGeneratedColumn()\n  id: number;\n}\n",
        encoding="utf-8")
    tables = scan_schema_files(tmp_path).tables
    assert digest(tables) == "team(id PK)\nusers(id PK, email UQ, team_id FK→team.id)"


def test_ac_m03_08_drift_between_models_and_sqlite(sqlite_repo):
    (sqlite_repo / "models.py").write_text(
        "class Employee(Base):\n    __tablename__ = 'employees'\n"
        "    id = Column(Integer, primary_key=True)\n    email = Column(String)\n"
        "    phone = Column(String)\n"
        "class Audit(Base):\n    __tablename__ = 'audit'\n"
        "    id = Column(Integer, primary_key=True)\n", encoding="utf-8")
    profile = analyse_database(sqlite_repo)
    assert profile.source == "sqlite_file"
    assert profile.drift == [
        "table audit in models but not in database",
        "table departments in database but not in models",
        "column employees.phone in models but not in database",
        "column employees.dept_id in database but not in models",
        "column employees.nickname in database but not in models"]


def test_drift_empty_when_equal():
    from factory.schemas.project import Column, Table

    table = Table(name="t", columns=[Column(name="id", type="INT", nullable=False)],
                  primary_key=["id"])
    assert drift([table], [table]) == []


def test_no_database_found(tmp_path):
    (tmp_path / "main.py").write_text("print(1)\n", encoding="utf-8")
    assert analyse_database(tmp_path) is None


def test_live_skipped_when_flag_off(tmp_path, monkeypatch):
    from factory.onboarding import database

    called = []
    monkeypatch.setattr(database, "_profile", lambda *a: called.append(a))
    assert analyse_database(tmp_path, live_url="postgresql://u@h/db") is None
    assert called == []
