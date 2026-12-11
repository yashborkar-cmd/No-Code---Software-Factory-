"""T04-02: context helpers (spec digest, code context, language brief)."""

from __future__ import annotations

from factory.agents.context import (
    code_context,
    detect_test_framework,
    language_brief,
    spec_digest,
)
from factory.llm.tokens import estimate
from factory.onboarding.index import CodeRef
from tests.unit.m04.conftest import REPO, make_profile
from tests.unit.m04.samples import todo_architecture, todo_requirements

SAMPLE = REPO / "fixtures" / "repos" / "python_fastapi"


def test_digest_has_one_line_per_item():
    digest = spec_digest(todo_requirements(), todo_architecture())
    lines = digest.splitlines()
    assert "FR-1: Create and list to-dos" in lines
    assert any(line.startswith("AC-1 (US-1): Given no to-dos; when I POST /todos")
               for line in lines)
    assert "POST /todos -> 201,422 [AC-1]" in lines
    assert any(line.startswith("table todos(id INTEGER PK, title TEXT NN") for line in lines)
    assert estimate(digest) < 800


def test_digest_filtered_to_criteria():
    digest = spec_digest(todo_requirements(), todo_architecture(), ["AC-3"])
    assert "AC-3" in digest and "AC-1" not in digest and "FR-1" not in digest
    assert "DELETE /todos/{todo_id} -> 204,404 [AC-3]" in digest
    assert "US-2" in digest and "US-1" not in digest
    assert "POST /todos" not in digest


def test_digest_is_capped():
    req = todo_requirements()
    many = req.model_copy(update={"functional": [
        req.functional[0].model_copy(update={"id": f"FR-{i}", "text": "x " * 40})
        for i in range(200)]})
    digest = spec_digest(many, None, max_tokens=300)
    assert estimate(digest) <= 320 and "more lines left out" in digest


def test_code_context_reads_numbered_snippets_within_budget():
    refs = [CodeRef(path="app/services.py", symbol="calculate_balance", start=25, end=27,
                    root=str(SAMPLE)),
            CodeRef(path="app/services.py", symbol="LeaveService.working_days", start=12,
                    end=19, root=str(SAMPLE))]
    text = code_context(None, refs, max_chars=2000)
    assert "# app/services.py:22-27 (calculate_balance)" in text
    assert "   25 | def calculate_balance" in text and "working_days" in text
    small = code_context(None, refs, max_chars=200)
    assert "working_days(self" not in small and len(small) <= 200


def test_code_context_skips_unreadable_refs():
    ref = CodeRef(path="missing.py", symbol="x", start=1, end=2, root=str(SAMPLE))
    assert code_context(None, [ref], max_chars=500) == ""


def test_language_brief_is_short_and_specific():
    brief = language_brief(make_profile())
    assert brief.startswith("Language: python; framework: fastapi; tests: pytest; package")
    assert estimate(brief) <= 80
    node = make_profile(language="node", framework="express", package_manager="npm",
                        test_command="npx jest")
    assert "tests: jest" in language_brief(node) and "camelCase" in language_brief(node)
    assert "template" in language_brief(None)


def test_detect_test_framework():
    def framework(**changes) -> str:
        return detect_test_framework(make_profile(**changes))

    assert detect_test_framework(None) == "pytest"
    assert framework(language="node", test_command="npx vitest run") == "vitest"
    assert framework(language="java", test_command="mvn -q test") == "junit"
    assert framework(language="csharp", test_command=None) == "xunit"
