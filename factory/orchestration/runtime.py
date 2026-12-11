"""Shared helpers for graph nodes: the per-node `RunContext`, the node wrapper (stop
reasons, budget stops, progress events) and agent calls with the alert-4 pause.

Nodes stay thin: each calls one agent or one service and returns a state patch.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, TypeVar

from factory.core.errors import BudgetExceeded, ContractError, ProviderFatal
from factory.core.interfaces import AgentContext
from factory.core.policy import BudgetLimits, Policy
from factory.onboarding.index import CodeIndex, build_index, load_index
from factory.orchestration.deps import Deps
from factory.orchestration.ledger import Ledger
from factory.orchestration.state import FactoryState, model
from factory.orchestration.strategies import StrategyConfig, config_for, gateway_for
from factory.orchestration.workspaces import RunWorkspace
from factory.schemas.common import Route, ValidationLevel
from factory.schemas.plan import DevTask, ImplementationPlan
from factory.schemas.project import ProjectMode, ProjectProfile
from factory.schemas.reports import TestReport
from factory.schemas.runs import RunStatus
from factory.schemas.specs import ArchitectureSpec, RequirementsSpec, TaskProfile
from factory.schemas.tickets import TicketStatus

log = logging.getLogger(__name__)
T = TypeVar("T")
V = ValidationLevel
TASK_LEVELS = (V.compile, V.import_, V.lint, V.contract)
STATIC_LEVELS = (V.compile, V.import_, V.lint)
ACTOR = "orchestrator"


class StopRun(Exception):
    """Ends the run early with a stop reason (delivered as a partial result)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class RunContext:
    """What a node needs about its run, built from `Deps` and the state."""

    def __init__(self, deps: Deps, state: FactoryState) -> None:
        self.deps = deps
        self.state = state
        self.run_id: str = state["run_id"]
        self.project_id: str = state["project_id"]
        self.epic_key: str = state["epic_key"]
        self.ws = RunWorkspace(deps.workspaces_root, self.project_id, self.run_id)
        self.ledger = Ledger(deps.tickets)

    # ---- configuration -------------------------------------------------------------
    @property
    def policy(self) -> Policy:
        return self.deps.policy

    @property
    def strategy(self) -> StrategyConfig:
        return config_for(self.state.get("strategy") or "parallel")

    @property
    def limits(self) -> BudgetLimits:
        return self.policy.budgets.for_preset(self.state.get("preset") or "balanced")

    @property
    def max_fixes(self) -> int:
        return min(self.policy.retries.fix_loop_max, self.limits.max_retries_per_task)

    # ---- state views -----------------------------------------------------------------
    @functools.cached_property
    def profile(self) -> ProjectProfile:
        profile = self.deps.projects.get_profile(self.project_id, self.state.get("profile_ref"))
        if profile is None:
            raise ContractError(f"project {self.project_id} has no profile")
        return profile

    @property
    def task_profile(self) -> TaskProfile | None:
        return model(self.state, "task_profile", TaskProfile)

    @property
    def route(self) -> Route | None:
        tp = self.task_profile
        return tp.route if tp else None

    @property
    def requirements(self) -> RequirementsSpec | None:
        return model(self.state, "requirements", RequirementsSpec)

    @property
    def architecture(self) -> ArchitectureSpec | None:
        return model(self.state, "architecture", ArchitectureSpec)

    @property
    def plan(self) -> ImplementationPlan:
        return model(self.state, "plan", ImplementationPlan) or ImplementationPlan(tasks=[])

    def task(self, task_id: str) -> DevTask:
        for task in self.plan.tasks:
            if task.id == task_id:
                return task
        raise ContractError(f"unknown task {task_id}")

    # ---- validation levels -------------------------------------------------------------
    def route_levels(self) -> list[ValidationLevel]:
        tp = self.task_profile
        levels = list(tp.validation) if tp else list(TASK_LEVELS)
        if self.profile.mode != ProjectMode.full:      # unverified: no test levels
            levels = [lv for lv in levels if lv in STATIC_LEVELS]
        return levels

    def task_levels(self) -> list[ValidationLevel]:
        return [lv for lv in self.route_levels() if lv in TASK_LEVELS]

    def full_levels(self) -> list[ValidationLevel]:
        return [lv for lv in self.route_levels() if lv != V.preview]

    async def run_checks(self, workspace: Path, levels: list[ValidationLevel],
                         test_ids: list[str] | None = None) -> TestReport:
        """Sandbox checks in a worker thread (the sandbox never touches the database)."""
        return await asyncio.to_thread(self.deps.sandbox.run_checks, workspace, self.profile,
                                       levels, test_ids)

    def index(self, workspace: Path, name: str) -> CodeIndex:
        return build_index(workspace, name, backend=self.deps.index_backend)

    def base_index(self) -> CodeIndex | None:
        path = self.profile.symbol_index_path
        if path and Path(path).is_file():
            return load_index(path)
        if self.ws.base.is_dir():
            return self.index(self.ws.base, self.profile.fingerprint)
        return None

    # ---- agents --------------------------------------------------------------------------
    def agent_ctx(self, ticket_key: str | None = None) -> AgentContext:
        return AgentContext(gateway=gateway_for(self.deps.gateway, self.strategy),
                            run_id=self.run_id, ticket_key=ticket_key, policy=self.policy,
                            profile=self.profile)

    async def call(self, fn: Callable[[], Awaitable[T]]) -> T:
        """Run an agent call. `ProviderFatal` raises alert 4 and pauses the whole run at
        this checkpoint; the answer `retry` calls again, `deliver_partial` stops the run."""
        from factory.orchestration.alerts import AlertService

        while True:
            try:
                return await fn()
            except ProviderFatal as exc:
                answer = AlertService(self.deps).provider_pause(self, exc)
                if answer == "deliver_partial":
                    raise StopRun("provider_failure") from exc
                self.deps.runs.set_status(self.run_id, RunStatus.running)

    # ---- tickets and events ------------------------------------------------------------
    def event(self, kind: str, **data: Any) -> None:
        self.deps.events.append(self.project_id, self.epic_key, kind,
                                {"run_id": self.run_id, **data}, ACTOR)

    def to_in_progress(self, key: str, reason: str) -> None:
        """Bring a ticket to in_progress with legal moves (reopening it if resolved)."""
        tickets = self.deps.tickets
        status = tickets.get(key).status
        if status == TicketStatus.in_progress:
            return
        if status == TicketStatus.resolved:
            tickets.move(key, TicketStatus.todo, reason)
            status = TicketStatus.todo
        if status in (TicketStatus.todo, TicketStatus.in_review):
            tickets.move(key, TicketStatus.in_progress, reason)

    def budget_snapshot(self) -> dict | None:
        tracker = getattr(self.deps.gateway, "budget", None)
        return tracker.snapshot(self.run_id) if tracker is not None else None


def node(fn: Callable[..., Awaitable[dict]]) -> Callable[..., Awaitable[dict]]:
    """Wrap a node method `(self, state)`: skip once a stop reason is set, turn
    `BudgetExceeded` and `StopRun` into a stop reason, and emit step events."""
    name = fn.__name__

    @functools.wraps(fn)
    async def wrapper(self, state: FactoryState) -> dict:
        if state.get("stop_reason") and name not in ("deliver",):
            return {}
        rc = RunContext(self.deps, state)
        rc.event("run_step", step=name, phase="start", task_id=state.get("task_id"))
        try:
            patch = await fn(self, rc) or {}
        except BudgetExceeded as exc:
            log.info("budget stop", extra={"fields": {"run_id": rc.run_id, "kind": exc.kind}})
            patch = {"stop_reason": f"budget:{exc.kind}", "errors": [str(exc)]}
        except StopRun as exc:
            patch = {"stop_reason": exc.reason}
        rc.event("run_step", step=name, phase="end", task_id=state.get("task_id"),
                 stop_reason=patch.get("stop_reason"))
        return patch

    return wrapper


__all__ = ["ACTOR", "STATIC_LEVELS", "TASK_LEVELS", "RunContext", "StopRun", "node"]
