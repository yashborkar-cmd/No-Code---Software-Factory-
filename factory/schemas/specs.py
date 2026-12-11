"""Requirements, architecture and classification contracts."""

from __future__ import annotations

from typing import Literal

from factory.schemas.common import (
    AgentName,
    Complexity,
    Route,
    StrictModel,
    TaskType,
    ValidationLevel,
)
from factory.schemas.project import Table


class Requirement(StrictModel):
    id: str
    text: str


class AcceptanceCriterion(StrictModel):
    id: str
    story_id: str | None
    given: str
    when: str
    then: str


class UserStory(StrictModel):
    id: str
    as_a: str
    i_want: str
    so_that: str
    criteria_ids: list[str]


class ClarifyingQuestion(StrictModel):
    text: str
    blocking: bool
    impact: Literal["low", "high"]
    default_answer: str


class RequirementsSpec(StrictModel):
    problem: str
    functional: list[Requirement]
    non_functional: list[Requirement]
    stories: list[UserStory]
    criteria: list[AcceptanceCriterion]
    assumptions: list[str]
    questions: list[ClarifyingQuestion]


class Endpoint(StrictModel):
    method: str
    path: str
    request_schema: dict | None
    response_schema: dict | None
    status_codes: list[int]
    criteria_ids: list[str]


class ModuleSpec(StrictModel):
    name: str
    files: list[str]
    depends_on: list[str]


class ArchitectureSpec(StrictModel):
    stack: str
    modules: list[ModuleSpec]
    tables: list[Table]
    endpoints: list[Endpoint]
    file_layout: list[str]
    security_notes: list[str]


class TaskProfile(StrictModel):
    task_type: TaskType
    complexity: Complexity
    route: Route
    needs_requirements: bool
    needs_architecture: bool
    agents: list[AgentName]
    parallel_groups: list[list[str]]
    validation: list[ValidationLevel]
    classified_by: Literal["rules", "llm"]
    confidence: float
    reasons: list[str]
