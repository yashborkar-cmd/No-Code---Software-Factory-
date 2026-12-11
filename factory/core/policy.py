"""Workflow policy: Pydantic model of `config/policy.yaml` and a hot-reloading store."""

from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, ValidationError, field_validator, model_validator

from factory.core.errors import ConfigError
from factory.schemas.common import AgentName, BudgetPreset, Route, StrictModel, ValidationLevel

log = logging.getLogger(__name__)


class BudgetLimits(StrictModel):
    max_tokens: int = Field(gt=0)
    max_cost_usd: float | None = None
    max_seconds: int = Field(gt=0)
    max_calls: int = Field(gt=0)
    max_retries_per_task: int = Field(ge=0)
    llm_review: bool = False
    model_tier_default: Literal["cheap", "strong"] = "cheap"


class Budgets(StrictModel):
    lean: BudgetLimits
    balanced: BudgetLimits
    thorough: BudgetLimits

    def for_preset(self, preset: BudgetPreset | str) -> BudgetLimits:
        return getattr(self, BudgetPreset(preset).value)


class Concurrency(StrictModel):
    max_epics: int = Field(default=2, ge=1)
    max_tasks_per_epic: int = Field(default=3, ge=1)
    max_sandboxes: int = Field(default=3, ge=1)
    max_previews: int = Field(default=3, ge=0)
    max_llm_in_flight: int = Field(default=3, ge=1)


class Timeouts(StrictModel):
    llm_read_s: float = Field(default=60, gt=0)
    llm_call_s: float = Field(default=120, gt=0)
    sandbox_stall_s: float = Field(default=120, gt=0)
    sandbox_total_s: float = Field(default=600, gt=0)
    preview_ttl_s: float = Field(default=1800, gt=0)


class Retries(StrictModel):
    fix_loop_max: int = Field(default=2, ge=0)
    repair_calls: int = Field(default=1, ge=0)
    provider_max_attempts: int = Field(default=4, ge=1)
    backoff_base_s: float = Field(default=1.0, ge=0)
    backoff_max_s: float = Field(default=30.0, ge=0)


class AlertDeadlines(StrictModel):
    provider_failure: int = Field(default=3600, gt=0)
    high_impact_ambiguity: int = Field(default=900, gt=0)
    low_pass_rate: int = Field(default=900, gt=0)


class AlertsPolicy(StrictModel):
    pass_rate_threshold: float = Field(default=0.8, ge=0, le=1)
    deadline_s: AlertDeadlines = AlertDeadlines()


class Limits(StrictModel):
    max_repo_files: int = Field(default=5000, gt=0)
    max_repo_mb: float = Field(default=200, gt=0)
    max_file_kb: float = Field(default=512, gt=0)


class AgentLimits(StrictModel):
    max_tokens: int = Field(gt=0)
    timeout_s: float = Field(gt=0)


class AgentsPolicy(StrictModel):
    classifier: AgentLimits
    analyst: AgentLimits
    architect: AgentLimits
    spec_combined: AgentLimits
    planner: AgentLimits
    developer: AgentLimits
    developer_fix: AgentLimits
    qa: AgentLimits
    reviewer: AgentLimits


class ComplexityThresholds(StrictModel):
    simple_max_words: int = 40
    medium_max_words: int = 150
    simple_max_entities: int = 2
    medium_max_entities: int = 6
    medium_max_integrations: int = 1
    large_repo_files: int = 500


class ClassifierPolicy(StrictModel):
    min_confidence: float = Field(default=0.7, ge=0, le=1)
    complexity: ComplexityThresholds = ComplexityThresholds()


class RoutePolicy(StrictModel):
    agents: list[AgentName]
    parallel_groups: list[list[AgentName]] = []
    validation: list[ValidationLevel] = []


class RedactionPolicy(StrictModel):
    """Sensitive-data guard settings. Redaction itself is always on (core, not a flag)."""

    pii: bool = False
    entropy_threshold: float = Field(default=4.0, gt=0)
    min_secret_len: int = Field(default=8, ge=1)
    extra_patterns: list[str] = []
    allow_patterns: list[str] = []

    @field_validator("extra_patterns", "allow_patterns")
    @classmethod
    def _compiles(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"invalid regex {pattern!r}: {exc}") from exc
        return patterns


class Features(StrictModel):
    bisect: bool = False
    model_routing: bool = False
    record_replay: bool = False
    live_database: bool = False
    java_profile: bool = False
    csharp_profile: bool = False
    github_pr: bool = False
    local_writeback: bool = False
    sse: bool = False
    drag_drop: bool = False
    notifications: bool = False
    strategy_comparison: bool = False


class Policy(StrictModel):
    budgets: Budgets
    concurrency: Concurrency = Concurrency()
    timeouts: Timeouts = Timeouts()
    retries: Retries = Retries()
    alerts: AlertsPolicy = AlertsPolicy()
    limits: Limits = Limits()
    agents: AgentsPolicy
    classifier: ClassifierPolicy = ClassifierPolicy()
    routes: dict[Route, RoutePolicy]
    redaction: RedactionPolicy = RedactionPolicy()
    features: Features = Features()

    @model_validator(mode="after")
    def _every_route(self) -> Policy:
        missing = set(Route) - set(self.routes)
        if missing:
            raise ValueError(f"routes missing: {sorted(m.value for m in missing)}")
        return self


def load_policy(path: Path) -> Policy:
    """Read and validate a policy file. Raises ConfigError."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read policy {path}: {exc}") from exc
    try:
        return Policy.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"invalid policy {path}: {exc}") from exc


class PolicyStore:
    """Hot-reloading policy holder.

    `get()` re-reads the file when its modification time changes (checked at most
    once per `check_interval_s`). An invalid file is logged and the last valid
    policy is kept. The first load must succeed.
    """

    def __init__(self, path: Path, check_interval_s: float = 1.0) -> None:
        self.path = Path(path)
        self.check_interval_s = check_interval_s
        self._lock = threading.Lock()
        self._policy = load_policy(self.path)
        self._mtime = self._read_mtime()
        self._last_check = time.monotonic()

    def _read_mtime(self) -> float | None:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return None

    def get(self) -> Policy:
        with self._lock:
            now = time.monotonic()
            if now - self._last_check < self.check_interval_s:
                return self._policy
            self._last_check = now
            mtime = self._read_mtime()
            if mtime is None or mtime == self._mtime:
                return self._policy
            self._mtime = mtime
            try:
                self._policy = load_policy(self.path)
                log.info("policy reloaded", extra={"fields": {"path": str(self.path)}})
            except ConfigError as exc:
                log.error("policy reload failed; keeping last valid policy",
                          extra={"fields": {"path": str(self.path), "error": str(exc)}})
            return self._policy
