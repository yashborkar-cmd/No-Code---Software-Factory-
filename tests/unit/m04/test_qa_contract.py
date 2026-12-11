"""T04-09: deterministic contract tests for FastAPI (AC-M04-08)."""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

from factory.agents.qa import CONTRACT_FILE, generate_contract_tests
from factory.schemas.specs import ArchitectureSpec, Endpoint
from tests.unit.m04.conftest import REPO, make_profile
from tests.unit.m04.samples import todo_architecture

TEMPLATE = REPO / "templates" / "fastapi_sqlite"


def run_pytest(workspace: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           *args], cwd=workspace, capture_output=True, text=True, timeout=300)


def template_arch(*endpoints: Endpoint) -> ArchitectureSpec:
    return ArchitectureSpec(stack="FastAPI + SQLite + pytest", modules=[], tables=[],
                            endpoints=list(endpoints), file_layout=[], security_notes=[])


HEALTH = Endpoint(method="GET", path="/health", request_schema=None,
                  response_schema={"type": "object"}, status_codes=[200], criteria_ids=[])


def test_ac_m04_08_contract_tests_pass_against_the_template_app(tmp_path):
    workspace = tmp_path / "app"
    shutil.copytree(TEMPLATE, workspace)
    (block,) = generate_contract_tests(template_arch(HEALTH), None)
    assert block.path == CONTRACT_FILE
    (workspace / block.path).write_text(block.content, encoding="utf-8")
    result = run_pytest(workspace, "-k", "contract", block.path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed" in result.stdout


def test_ac_m04_08_contract_tests_fail_when_an_endpoint_is_missing(tmp_path):
    workspace = tmp_path / "app"
    shutil.copytree(TEMPLATE, workspace)
    missing = Endpoint(method="GET", path="/todos", request_schema=None, response_schema=None,
                       status_codes=[200], criteria_ids=["AC-2"])
    (block,) = generate_contract_tests(template_arch(HEALTH, missing), None)
    (workspace / block.path).write_text(block.content, encoding="utf-8")
    result = run_pytest(workspace, "-k", "contract", block.path)
    assert result.returncode == 1
    assert "test_contract_get_todos_200_ac_2 FAILED" in result.stdout or \
        "FAILED tests/test_contract.py::test_contract_get_todos_200_ac_2" in result.stdout


def test_one_test_per_endpoint_and_status_code_named_with_criteria():
    (block,) = generate_contract_tests(todo_architecture(), make_profile())
    tree = ast.parse(block.content)
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)
             and n.name.startswith("test_")]
    assert names == [
        "test_contract_routes_registered",
        "test_contract_get_todos_200_ac_2",
        "test_contract_post_todos_201_ac_1",
        "test_contract_post_todos_422_ac_1",
        "test_contract_get_todos_by_todo_id_200",
        "test_contract_get_todos_by_todo_id_404",
        "test_contract_delete_todos_by_todo_id_204_ac_3",
        "test_contract_delete_todos_by_todo_id_404_ac_3",
    ]
    assert "created = contract_client.post(\"/todos\", json={'title': 'sample'})" in block.content
    assert "from app.main import app as application" in block.content
    assert "@pytest.mark.skip" not in block.content


def test_untestable_status_is_skipped_with_a_reason():
    odd = Endpoint(method="PUT", path="/things/{thing_id}", request_schema=None,
                   response_schema=None, status_codes=[200, 409], criteria_ids=[])
    (block,) = generate_contract_tests(template_arch(odd), None)
    assert block.content.count("@pytest.mark.skip(reason=") == 2


def test_contract_text_never_becomes_code():
    evil = Endpoint(method="GET", path='/x"); import os; os.system("boom")  #{id}',
                    request_schema={"type": "object",
                                    "properties": {'a"]); import os  #': {"type": "string"}}},
                    response_schema=None, status_codes=[404], criteria_ids=[])
    bad_method = evil.model_copy(update={"method": "EXEC"})
    (block,) = generate_contract_tests(template_arch(evil, bad_method), None)
    tree = ast.parse(block.content)
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute)}
    assert "system" not in calls and "EXEC" not in block.content
    assert not any(isinstance(n, ast.Import) and n.names[0].name == "os" for n in tree.body)


def test_other_stacks_get_no_generated_file():
    assert generate_contract_tests(todo_architecture(),
                                   make_profile(language="node", framework="express")) == []
    assert generate_contract_tests(template_arch(), None) == []
