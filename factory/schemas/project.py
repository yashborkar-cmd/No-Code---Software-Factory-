"""Projects, their sources and onboarding profiles."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, field_validator, model_validator

from factory.core.ids import validate_project_key
from factory.schemas.common import StrictModel
from factory.schemas.security import SecretFinding


class SourceKind(StrEnum):
    github = "github"
    local = "local"
    new = "new"


class ProjectSource(StrictModel):
    kind: SourceKind
    url: str | None = None
    branch: str | None = None
    path: str | None = None

    @model_validator(mode="after")
    def _required_by_kind(self) -> ProjectSource:
        if self.kind == SourceKind.github and not self.url:
            raise ValueError("a github source needs a url")
        if self.kind == SourceKind.local and not self.path:
            raise ValueError("a local source needs a path")
        return self


class Project(StrictModel):
    id: str
    key: str
    name: str
    source: ProjectSource
    created_at: AwareDatetime

    @field_validator("key")
    @classmethod
    def _key(cls, value: str) -> str:
        try:
            return validate_project_key(value)
        except Exception as exc:  # ContractError -> pydantic ValueError
            raise ValueError(str(exc)) from exc


class LanguageId(StrEnum):
    python = "python"
    node = "node"
    java = "java"
    csharp = "csharp"
    unknown = "unknown"


class ProjectMode(StrEnum):
    full = "full"
    unverified = "unverified"
    analysis_only = "analysis_only"


class Column(StrictModel):
    name: str
    type: str
    nullable: bool
    unique: bool = False


class ForeignKey(StrictModel):
    column: str
    ref_table: str
    ref_column: str


class Table(StrictModel):
    name: str
    columns: list[Column]
    primary_key: list[str]
    foreign_keys: list[ForeignKey] = []
    indexes: list[str] = []


class DatabaseProfile(StrictModel):
    engine: str
    source: Literal["sqlite_file", "schema_files", "live"]
    tables: list[Table]
    drift: list[str] = []
    digest: str


class BaselineResult(StrictModel):
    passed: list[str]
    failed: list[str]
    errored: list[str]
    duration_s: float


class ProjectProfile(StrictModel):
    project_id: str
    fingerprint: str
    language: LanguageId
    framework: str | None
    package_manager: str | None
    install_command: str | None
    build_command: str | None
    test_command: str | None
    start_command: str | None
    entry_points: list[str]
    file_count: int
    outline: str
    symbol_index_path: str
    database: DatabaseProfile | None
    baseline: BaselineResult | None
    mode: ProjectMode
    created_at: AwareDatetime
    secret_findings: list[SecretFinding] = []
