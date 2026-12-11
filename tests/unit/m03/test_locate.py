"""T03-09: `locate` and `read_snippet` (AC-M03-06)."""

from __future__ import annotations

import pytest

from factory.core.errors import PathViolation
from factory.onboarding.index import CodeRef, build_index, locate, read_snippet, tokens

from .conftest import REPOS


@pytest.fixture(scope="module")
def py_index():
    return build_index(REPOS / "python_fastapi", "fp")


@pytest.fixture(scope="module")
def node_index():
    return build_index(REPOS / "node_express", "fp")


def test_tokens_split_words():
    assert tokens("calculateBalance calculate_balance") == {"calculate", "balance"}
    assert {"leave", "leaves"} <= tokens("leaves")


def test_ac_m03_06_keyword_query_python(py_index):
    refs = locate(py_index, ["working days are counted wrong"])
    assert refs[0].symbol == "LeaveService.working_days"
    assert (refs[0].path, refs[0].start, refs[0].end) == ("app/services.py", 12, 19)


def test_ac_m03_06_keyword_query_route(py_index):
    refs = locate(py_index, ["GET", "leave", "by", "id", "returns", "500"])
    assert refs[0].symbol == "get_leave"


def test_ac_m03_06_keyword_query_node(node_index):
    assert locate(node_index, "discount code not applied")[0].symbol == \
        "DiscountService.applyDiscount"
    assert locate(node_index, ["computeTotal"])[0].symbol == "computeTotal"


def test_ac_m03_06_python_traceback(py_index):
    traceback = (
        "Traceback (most recent call last):\n"
        '  File "/work/tests/test_leaves.py", line 7, in test_working_days\n'
        "    assert LeaveService().working_days(a, b) == 5\n"
        '  File "/work/app/services.py", line 17, in working_days\n'
        "    current += timedelta(days=1)\n"
        "TypeError: unsupported operand\n")
    refs = locate(py_index, ["failure"], traceback=traceback)
    assert refs[0].symbol == "LeaveService.working_days"


def test_ac_m03_06_node_traceback(node_index):
    traceback = (
        "TypeError: Cannot read properties of undefined (reading 'reduce')\n"
        "    at computeTotal (/work/src/services/pricing.js:4:26)\n"
        "    at /work/src/routes/orders.js:17:51\n"
        "    at Layer.handle (/work/node_modules/express/lib/router/layer.js:95:5)\n")
    refs = locate(node_index, [], traceback=traceback)
    assert [r.symbol for r in refs[:2]] == ["computeTotal", "POST /orders"]


def test_ac_m03_06_windows_paths_in_traceback(py_index):
    traceback = ('Traceback (most recent call last):\n'
                 '  File "C:\\ws\\app\\routers\\leaves.py", line 30, in create_leave\n')
    assert locate(py_index, [], traceback=traceback)[0].symbol == "create_leave"


def test_ac_m03_06_limit_and_no_match(py_index):
    assert len(locate(py_index, ["leave"], limit=2)) == 2
    assert locate(py_index, ["zebra unicorn"]) == []


def test_read_snippet_has_context_and_numbers(py_index):
    ref = locate(py_index, ["calculate balance"])[0]
    snippet = read_snippet(ref)
    assert snippet.splitlines()[0] == "# app/services.py:22-27 (calculate_balance)"
    assert "   25 | def calculate_balance(allowance: int, used: int) -> int:" in snippet


def test_read_snippet_redacts(tmp_path):
    (tmp_path / "cfg.py").write_text(
        'def connect():\n    db_password = "Sunset-Lake-2026"\n    return db_password\n',
        encoding="utf-8")
    index = build_index(tmp_path, "fp")
    mapping: dict[str, str] = {}
    snippet = read_snippet(locate(index, ["connect"])[0], mapping=mapping)
    assert "Sunset-Lake-2026" not in snippet
    assert "[REDACTED:password_1]" in snippet
    again = read_snippet(locate(index, ["connect"])[0], mapping=mapping)
    assert again == snippet  # stable placeholder with a shared mapping


def test_read_snippet_refuses_escaping_paths(tmp_path):
    with pytest.raises(PathViolation):
        read_snippet(CodeRef(path="../outside.py", symbol="x", start=1, end=1),
                     root=tmp_path)
