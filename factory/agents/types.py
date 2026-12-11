"""Inputs and outputs local to M04. The orchestrator (M05) imports them from here.

Shared contracts stay in `factory.schemas`; these types only describe what one agent
takes or returns.
"""

from __future__ import annotations

from pydantic import Field

from factory.core.errors import ParseError
from factory.onboarding.index import CodeIndex, CodeRef
from factory.schemas.code import FileBlock
from factory.schemas.common import Complexity, StrictModel, TaskType
from factory.schemas.plan import DevTask, ImplementationPlan
from factory.schemas.project import ProjectProfile, SourceKind
from factory.schemas.reports import ReviewIssue, TestFailure
from factory.schemas.specs import (
    AcceptanceCriterion,
    ArchitectureSpec,
    RequirementsSpec,
    TaskProfile,
)


class OutputRejected(ParseError):
    """Parsed output broke an agent rule (scope, ambiguous edit, missing marker)."""


# ---- classifier --------------------------------------------------------------------

class ClassifierInput(StrictModel):
    request: str
    source_kind: SourceKind
    profile: ProjectProfile | None = None


class ClassifierLLMOutput(StrictModel):
    """The only fields the cheap fallback call returns."""

    task_type: TaskType
    complexity: Complexity


# ---- analyst, architect, combined ----------------------------------------------------

class AnalystInput(StrictModel):
    request: str
    complexity: Complexity = Complexity.medium
    outline: str | None = None
    database_digest: str | None = None
    routes: list[str] = []


class ArchitectInput(StrictModel):
    requirements: RequirementsSpec
    new_app: bool
    profile: ProjectProfile | None = None
    template_layout: list[str] = []


class CombinedSpecInput(StrictModel):
    request: str
    complexity: Complexity = Complexity.medium
    profile: ProjectProfile | None = None
    routes: list[str] = []


class CombinedSpec(StrictModel):
    requirements: RequirementsSpec
    architecture: ArchitectureSpec


# ---- planner ------------------------------------------------------------------------

class PlannerInput(StrictModel):
    task: TaskProfile
    architecture: ArchitectureSpec | None = None
    bug_refs: list[CodeRef] = []
    request: str = ""


class PlannerEdges(StrictModel):
    """LLM fallback output: `[task, depends_on]` pairs."""

    edges: list[list[str]]


# ---- developer ----------------------------------------------------------------------

class DeveloperInput(StrictModel):
    task: DevTask
    requirements: RequirementsSpec | None = None
    architecture: ArchitectureSpec | None = None
    code_refs: list[CodeRef] = []
    handoff_notes: dict[str, str] = {}       # dependency task id -> its handoff note
    file_layout: list[str] = []
    workspace: str | None = None             # task workspace, read to check edit blocks


class DeveloperFixInput(StrictModel):
    task: DevTask
    failures: list[TestFailure]
    snippets: list[CodeRef] = []
    criteria: list[AcceptanceCriterion] = []
    previous_summary: str = ""
    workspace: str | None = None


# ---- QA -----------------------------------------------------------------------------

class QACriteriaInput(StrictModel):
    criteria: list[AcceptanceCriterion]
    architecture: ArchitectureSpec | None = None
    existing_test_style: str | None = None   # a short sample of the project's tests


class BugDraft(StrictModel):
    title: str
    description: str
    fingerprint: str
    criteria_ids: list[str]
    suspected_task_id: str | None


# ---- reviewer -----------------------------------------------------------------------

class ReviewerInput(StrictModel):
    changed_files: list[FileBlock]
    previous_contents: dict[str, str] = {}   # path -> content before the change
    task: DevTask | None = None
    plan: ImplementationPlan | None = None
    architecture: ArchitectureSpec | None = None
    safety_issues: list[ReviewIssue] = []    # from M02's safety scan
    index: CodeIndex | None = None           # M03 index of the task workspace
    baseline_routes: list[str] = []          # "GET /x" routes that existed before the run
    allowed_dependencies: list[str] = []
    complexity: Complexity = Complexity.medium
    llm_review_allowed: bool = False         # the preset's `llm_review`
    budget_remaining: bool = True
    max_function_lines: int = Field(default=80, gt=0)


__all__ = [
    "AnalystInput", "ArchitectInput", "BugDraft", "ClassifierInput", "ClassifierLLMOutput",
    "CombinedSpec", "CombinedSpecInput", "DeveloperFixInput", "DeveloperInput",
    "OutputRejected", "PlannerEdges", "PlannerInput", "QACriteriaInput", "ReviewerInput",
]
