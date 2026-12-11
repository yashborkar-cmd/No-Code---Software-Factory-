"""T03-10: repository outline (AC-M03-07)."""

from __future__ import annotations

import pytest

from factory.core.policy import Features
from factory.onboarding.detect import detect
from factory.onboarding.index import build_index
from factory.onboarding.outline import MAX_CHARS, build_outline
from factory.sandbox.profiles import LanguageRegistry
from factory.schemas.project import Column, DatabaseProfile, Table

from .conftest import CONFIG_DIR, REPOS, TEMPLATES

REGISTRY = LanguageRegistry(CONFIG_DIR, Features(java_profile=True, csharp_profile=True))


def _outline(base, database=None):
    return build_outline(base, detect(base, REGISTRY), build_index(base, "fp"), database)


@pytest.mark.parametrize("name", ["python_fastapi", "node_express", "java_spring",
                                  "csharp_aspnet", "secrets_repo"])
def test_ac_m03_07_outline_under_limit(name):
    text = _outline(REPOS / name)
    assert 0 < len(text) <= MAX_CHARS
    assert text.startswith("Language: ")


def test_ac_m03_07_template_outline_under_limit():
    assert len(_outline(TEMPLATES / "fastapi_sqlite")) <= MAX_CHARS


def test_outline_content_python():
    db = DatabaseProfile(engine="sqlite", source="schema_files", digest="", tables=[
        Table(name="departments", columns=[Column(name="id", type="INTEGER", nullable=False)],
              primary_key=["id"])])
    text = _outline(REPOS / "python_fastapi", db)
    assert "Language: python (fastapi); package manager pip; mode full" in text
    assert "app/ application code" in text and "tests/ tests" in text
    assert "Entry points: app/main.py" in text
    assert "Code areas: app, app/routers" in text
    assert "GET /leaves/{leave_id}" in text and "POST /leaves" in text
    assert "Tests: 2 files in tests" in text
    assert "Database (sqlite, schema_files): departments" in text


def test_outline_java_code_areas_drop_package_prefix():
    text = _outline(REPOS / "java_spring")
    assert "Code areas (in src/main/java/com/acme/shop): ., model, service, web" in text
    assert "GET /products/{id}" in text


def test_outline_stays_under_limit_for_many_routes(tmp_path):
    lines = ["from fastapi import FastAPI", "app = FastAPI()"]
    for i in range(200):
        lines += [f"@app.get('/resource_number_{i}/items/{{item_id}}')",
                  f"def handler_{i}(item_id: int):", "    return {}"]
    (tmp_path / "main.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    text = _outline(tmp_path)
    assert len(text) <= MAX_CHARS
    assert "more)" in text


def test_outline_redacted(tmp_path):
    (tmp_path / "x.py").write_text("def f():\n    pass\n", encoding="utf-8")
    db = DatabaseProfile(engine="postgres", source="schema_files", digest="", tables=[
        Table(name="postgres://u:FakePassw0rd-123@h/db", columns=[], primary_key=[])])
    text = _outline(tmp_path, db)
    assert "FakePassw0rd-123" not in text
