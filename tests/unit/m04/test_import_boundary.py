"""T04-15: import boundary (AC-M04-11). Agents never import storage, ticket, sandbox or
orchestration code, never reach a provider directly, and never construct another agent."""

from __future__ import annotations

import ast
import importlib
import pkgutil
from pathlib import Path

import pytest

import factory.agents
from factory.agents.base import BaseAgent

AGENTS_DIR = Path(factory.agents.__file__).parent
FILES = sorted(AGENTS_DIR.rglob("*.py"))
FORBIDDEN = (
    "factory.storage", "factory.sandbox", "factory.orchestration", "factory.web",
    "factory.delivery", "factory.schemas.tickets", "factory.llm.gateway",
    "factory.llm.providers", "factory.llm.cache", "factory.llm.budget", "factory.llm.usage",
    "httpx", "requests", "docker", "sqlite3", "subprocess", "langchain", "openai",
    "anthropic",
)
ONBOARDING_ALLOWED = {"factory.onboarding.index"}


def imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found += [node.module] + [f"{node.module}.{a.name}" for a in node.names]
    return found


@pytest.mark.parametrize("path", FILES, ids=[str(p.relative_to(AGENTS_DIR)) for p in FILES])
def test_ac_m04_11_no_forbidden_imports(path):
    for module in imported_modules(path):
        assert not module.startswith(FORBIDDEN), f"{path.name} imports {module}"
        if module.startswith("factory.onboarding"):
            assert any(module == a or module.startswith(a + ".") for a in ONBOARDING_ALLOWED), \
                f"{path.name} imports {module}"


def agent_classes() -> dict[str, str]:
    """Agent class name -> defining module."""
    found = {}
    for info in pkgutil.iter_modules(factory.agents.__path__, "factory.agents."):
        module = importlib.import_module(info.name)
        for name, value in vars(module).items():
            if isinstance(value, type) and issubclass(value, BaseAgent) and value is not \
                    BaseAgent and value.__module__ == info.name:
                found[name] = info.name
    return found


def test_ac_m04_11_agents_never_construct_or_call_each_other():
    classes = agent_classes()
    assert set(classes) == {"Classifier", "Analyst", "Architect", "CombinedSpecAgent",
                            "Planner", "Developer", "QAEngineer", "Reviewer"}
    for path in FILES:
        module = "factory.agents." + ".".join(path.relative_to(AGENTS_DIR).with_suffix("")
                                              .parts)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                owner = classes.get(node.func.id)
                assert owner is None or owner == module, \
                    f"{path.name} constructs agent {node.func.id}"


def test_ac_m04_11_llm_calls_only_through_the_context_gateway():
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        assert "Gateway(" not in text and "build_gateway" not in text, path.name
