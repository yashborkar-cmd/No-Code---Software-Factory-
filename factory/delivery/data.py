"""Plain data holders for the report. `collect.py` fills them; `report.py` renders them.
No value of a secret is ever stored here: only kind, location (path and line) and counts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from factory.schemas.specs import ArchitectureSpec


@dataclass
class CriterionRow:
    id: str
    text: str
    tests: list[str]
    result: str                       # pass | fail | untested


@dataclass
class ChangedFile:
    path: str
    status: str                       # added | modified | deleted
    added: int
    removed: int


@dataclass
class ParkedTask:
    id: str
    title: str
    reason: str


@dataclass
class Metrics:
    calls: int = 0
    cache_hits: int = 0
    errors: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    token_sources: list[str] = field(default_factory=list)
    cost_usd: float | None = None
    unknown_cost_calls: int = 0
    seconds: float | None = None
    retries: int = 0
    agents_run: list[str] = field(default_factory=list)
    agents_skipped: list[str] = field(default_factory=list)


@dataclass
class RepoFinding:
    kind: str
    path: str
    line: int | None


@dataclass
class Sensitive:
    request_counts: dict[str, int] = field(default_factory=dict)
    repository_counts: dict[str, int] = field(default_factory=dict)
    repository_findings: list[RepoFinding] = field(default_factory=list)
    introduced: list[RepoFinding] = field(default_factory=list)   # blocked, by the factory


@dataclass
class ReportData:
    run_id: str
    title: str
    request: str
    route: str
    status: str
    labels: list[str]
    pass_rate: float | None
    stop_reason: str | None = None
    preview_url: str | None = None
    preview_expires: datetime | None = None
    preview_note: str | None = None          # why there is no preview, or its smoke result
    isolation: str | None = None
    criteria: list[CriterionRow] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    architecture: ArchitectureSpec | None = None
    changed: list[ChangedFile] = field(default_factory=list)
    parked: list[ParkedTask] = field(default_factory=list)
    metrics: Metrics = field(default_factory=Metrics)
    sensitive: Sensitive = field(default_factory=Sensitive)
    deploy_files: list[str] = field(default_factory=list)
    is_new_app: bool = False


__all__ = ["ChangedFile", "CriterionRow", "Metrics", "ParkedTask", "RepoFinding",
           "ReportData", "Sensitive"]
