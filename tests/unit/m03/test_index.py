"""T03-08: code index for Python, JavaScript, TypeScript, Java and C#, with routes
(AC-M03-05). Every test runs on the fallback parsers; the tree-sitter variants run
where the tree-sitter binding loads and are skipped with a reason otherwise."""

from __future__ import annotations

import pytest

from factory.onboarding.index import build_index, index_path, load_index, save_index
from factory.onboarding.parsers import treesitter_available

from .conftest import REPOS

BACKENDS = [
    "fallback",
    pytest.param("treesitter", marks=pytest.mark.skipif(
        not treesitter_available(),
        reason="tree-sitter native binding cannot load on this host")),
]


def _symbols(index, path):
    return {(s.kind, s.qualname) for s in index.symbols if s.path == path}


def _routes(index):
    return {(r.method, r.path, r.handler) for r in index.routes}


@pytest.fixture(params=BACKENDS)
def backend(request):
    return request.param


def test_ac_m03_05_python(backend):
    index = build_index(REPOS / "python_fastapi", "fp", backend=backend)
    assert index.backend == backend
    assert {("class", "LeaveService"), ("method", "LeaveService.working_days"),
            ("method", "LeaveService.can_approve"), ("function", "calculate_balance")
            } <= _symbols(index, "app/services.py")
    assert {("GET", "/leaves", "list_leaves"), ("POST", "/leaves", "create_leave"),
            ("GET", "/leaves/{leave_id}", "get_leave"), ("GET", "/health", "health")
            } <= _routes(index)
    sym = next(s for s in index.symbols if s.qualname == "LeaveService.working_days")
    assert (sym.start, sym.end) == (12, 19)
    assert sym.signature == "def working_days(self, start: date, end: date) -> int"
    get_leave = next(s for s in index.symbols if s.name == "get_leave")
    assert get_leave.start == 35  # the decorator line


def test_ac_m03_05_javascript_and_typescript(backend):
    index = build_index(REPOS / "node_express", "fp", backend=backend)
    assert {("function", "computeTotal"), ("function", "formatPrice")
            } <= _symbols(index, "src/services/pricing.js")
    assert {("class", "DiscountService"), ("method", "DiscountService.applyDiscount"),
            ("method", "DiscountService.register"), ("function", "isValidCode")
            } <= _symbols(index, "src/services/discount.ts")
    assert ("function", "start") in _symbols(index, "src/server.js")
    # router mounted with app.use("/orders", orders): prefix applied
    assert {("GET", "/orders", None), ("GET", "/orders/:id", None), ("POST", "/orders", None),
            ("GET", "/health", None)} <= _routes(index)
    route = next(s for s in index.symbols if s.kind == "route" and s.name == "GET /orders/:id")
    assert (route.start, route.end) == (9, 13)


def test_ac_m03_05_java(backend):
    index = build_index(REPOS / "java_spring", "fp", backend=backend)
    path = "src/main/java/com/acme/shop/web/ProductController.java"
    assert {("class", "ProductController"), ("method", "ProductController.getProduct"),
            ("method", "ProductController.createProduct")} <= _symbols(index, path)
    assert {("GET", "/products", "ProductController.listProducts"),
            ("GET", "/products/{id}", "ProductController.getProduct"),
            ("POST", "/products", "ProductController.createProduct")} <= _routes(index)


def test_ac_m03_05_csharp(backend):
    index = build_index(REPOS / "csharp_aspnet", "fp", backend=backend)
    assert {("class", "ItemsController"), ("method", "ItemsController.GetItem"),
            ("method", "ItemsController.ReorderQuantity")
            } <= _symbols(index, "Api/Controllers/ItemsController.cs")
    assert {("class", "Item"), ("class", "Warehouse")} <= _symbols(index, "Api/Models/Item.cs")
    assert {("GET", "/api/items", "ItemsController.GetItems"),
            ("GET", "/api/items/{id}", "ItemsController.GetItem"),
            ("POST", "/api/items", "ItemsController.CreateItem"),
            ("GET", "/health", None)} <= _routes(index)


def test_flask_and_controller_token_routes(tmp_path, backend):
    (tmp_path / "web.py").write_text(
        "from flask import Blueprint\n"
        "bp = Blueprint('users', __name__, url_prefix='/users')\n\n"
        "@bp.route('/<int:uid>', methods=['GET', 'DELETE'])\n"
        "def user(uid):\n    return {}\n", encoding="utf-8")
    (tmp_path / "C.cs").write_text(
        "[Route(\"api/[controller]\")]\npublic class OrdersController {\n"
        "    [HttpPut(\"{id}\")]\n    public void Update(int id) { }\n}\n", encoding="utf-8")
    routes = _routes(build_index(tmp_path, "fp", backend=backend))
    assert {("GET", "/users/<int:uid>", "user"), ("DELETE", "/users/<int:uid>", "user"),
            ("PUT", "/api/Orders/{id}", "OrdersController.Update")} <= routes


def test_comments_and_strings_do_not_create_symbols(tmp_path, backend):
    (tmp_path / "a.js").write_text(
        "// function fake() {}\nconst s = \"function alsoFake() {\";\n"
        "/* class Nope { m() {} } */\nconst re = /[{}]/;\nfunction real() {\n  return 1;\n}\n",
        encoding="utf-8")
    index = build_index(tmp_path, "fp", backend=backend)
    assert [(s.name, s.start, s.end) for s in index.symbols] == [("real", 5, 7)]


def test_skips_generated_and_large_files(tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "lib.js").write_text("function lib() {}\n", encoding="utf-8")
    (tmp_path / "big.py").write_text("x = 1\n" * 40_000, encoding="utf-8")
    (tmp_path / "ok.py").write_text("def ok():\n    pass\n", encoding="utf-8")
    index = build_index(tmp_path, "fp")
    assert [f.path for f in index.files] == ["ok.py"]
    assert index.skipped == ["big.py"]


def test_syntax_error_file_is_indexed_without_symbols(tmp_path):
    (tmp_path / "bad.py").write_text("def broken(:\n", encoding="utf-8")
    index = build_index(tmp_path, "fp", backend="fallback")
    assert [f.path for f in index.files] == ["bad.py"] and index.symbols == []


def test_signatures_are_redacted(tmp_path):
    (tmp_path / "db.py").write_text(
        'def connect(db_password="Sunset-Lake-2026"):\n    pass\n', encoding="utf-8")
    index = build_index(tmp_path, "fp")
    assert "Sunset-Lake-2026" not in index.model_dump_json()
    assert "[REDACTED:password_1]" in index.symbols[0].signature


def test_save_and_load_round_trip(tmp_path):
    index = build_index(REPOS / "python_fastapi", "a" * 40)
    path = index_path(tmp_path / "p1", index.fingerprint)
    assert path == (tmp_path / "p1" / "index" / ("a" * 40 + ".json")).resolve()
    save_index(index, path)
    assert load_index(path) == index
