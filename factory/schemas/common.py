"""Shared enums and the strict base model."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Base for every shared contract: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


class TaskType(StrEnum):
    new_app = "new_app"
    feature = "feature"
    bug_fix = "bug_fix"
    refactor = "refactor"


class Complexity(StrEnum):
    simple = "simple"
    medium = "medium"
    complex = "complex"


class Route(StrEnum):
    bug_fix = "bug_fix"
    feature = "feature"
    new_app = "new_app"
    analysis_only = "analysis_only"


class AgentName(StrEnum):
    classifier = "classifier"
    analyst = "analyst"
    architect = "architect"
    planner = "planner"
    developer = "developer"
    qa = "qa"
    reviewer = "reviewer"


class TokenSource(StrEnum):
    provider = "provider"
    estimated = "estimated"
    unknown = "unknown"


class CostSource(StrEnum):
    configured_price = "configured_price"
    unknown = "unknown"


class Severity(StrEnum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"


class BudgetPreset(StrEnum):
    lean = "lean"
    balanced = "balanced"
    thorough = "thorough"


class Strategy(StrEnum):
    sequential = "sequential"
    adaptive = "adaptive"
    parallel = "parallel"


class ValidationLevel(StrEnum):
    compile = "compile"
    import_ = "import"
    lint = "lint"
    contract = "contract"
    acceptance = "acceptance"
    preview = "preview"


def utcnow() -> datetime:
    """Timezone-aware current UTC time (all timestamps use this)."""
    return datetime.now(UTC)
