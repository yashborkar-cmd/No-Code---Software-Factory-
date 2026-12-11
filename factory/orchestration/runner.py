"""Running a graph thread: start a run, resume it after an alert or a restart.

`Orchestrator` owns the compiled graph and the LangGraph SQLite checkpointer
(`data/checkpoints.db`, thread id = run id). A run that ends at an `interrupt`
(alert 4 or 7) is `waiting_human`; `resume(run_id, answer)` continues it with
`Command(resume=answer)`, and `resume(run_id)` continues a run interrupted by a crash
from its last checkpoint, without repeating finished nodes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from factory.core.errors import ContractError
from factory.core.ids import new_id
from factory.orchestration.deps import Deps
from factory.orchestration.graph import build_graph
from factory.orchestration.state import serializer
from factory.schemas.common import BudgetPreset, Strategy, utcnow
from factory.schemas.runs import Run, RunStatus

log = logging.getLogger(__name__)
RECURSION_LIMIT = 2000


def create_run(deps: Deps, project_id: str, epic_key: str, *,
               strategy: Strategy | str = Strategy.parallel,
               preset: BudgetPreset | str = BudgetPreset.balanced) -> Run:
    """A queued run of an epic (the web app does this when an epic is submitted)."""
    return deps.runs.create(Run(id=new_id(), project_id=project_id, epic_key=epic_key,
                                strategy=Strategy(strategy), preset=BudgetPreset(preset),
                                status=RunStatus.queued, stop_reason=None,
                                started_at=utcnow(), finished_at=None))


def initial_state(deps: Deps, run_id: str) -> dict[str, Any]:
    run = deps.runs.get(run_id)
    if run is None:
        raise ContractError(f"unknown run {run_id}")
    epic = deps.tickets.get(run.epic_key)
    request = epic.description.strip() or epic.title
    return {"run_id": run.id, "project_id": run.project_id, "epic_key": run.epic_key,
            "request": request, "strategy": run.strategy.value, "preset": run.preset.value,
            "task_results": {}, "handoff_notes": {}, "alerts": [], "errors": [],
            "skipped_agents": [], "labels": [], "gated": []}


@dataclass
class Outcome:
    run_id: str
    status: RunStatus
    interrupts: list[dict] = field(default_factory=list)
    values: dict[str, Any] = field(default_factory=dict)

    @property
    def waiting(self) -> bool:
        return bool(self.interrupts)


class Orchestrator:
    """`async with Orchestrator(deps) as orch: await orch.start(run_id)`."""

    def __init__(self, deps: Deps) -> None:
        self.deps = deps
        self._conn: aiosqlite.Connection | None = None
        self.app = None

    async def __aenter__(self) -> Orchestrator:
        path = self.deps.checkpoint_path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(path))
        saver = AsyncSqliteSaver(self._conn, serde=serializer())
        await saver.setup()
        self.app = build_graph(self.deps).compile(checkpointer=saver)
        return self

    async def __aexit__(self, *exc) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @staticmethod
    def config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}, "recursion_limit": RECURSION_LIMIT}

    async def has_checkpoint(self, run_id: str) -> bool:
        snapshot = await self.app.aget_state(self.config(run_id))
        return bool(snapshot.values)

    async def start(self, run_id: str) -> Outcome:
        """Start a run, or continue it from its checkpoint if it already began."""
        if await self.has_checkpoint(run_id):
            return await self._invoke(run_id, None)
        return await self._invoke(run_id, initial_state(self.deps, run_id))

    async def resume(self, run_id: str, answer: str | None = None) -> Outcome:
        """Continue a run: with an alert answer (`Command(resume=answer)`), or from its last
        checkpoint after a restart. When several parallel tasks wait on the same alert
        (alert 4 hits every task in flight), each pending interrupt gets the answer."""
        if answer is None:
            return await self._invoke(run_id, None)
        snapshot = await self.app.aget_state(self.config(run_id))
        pending = [i.id for task in snapshot.tasks for i in task.interrupts]
        resume = {i: answer for i in pending} if len(pending) > 1 else answer
        return await self._invoke(run_id, Command(resume=resume))

    async def _invoke(self, run_id: str, payload: Any) -> Outcome:
        try:
            await self.app.ainvoke(payload, self.config(run_id))
        except Exception as exc:
            log.exception("run failed", extra={"fields": {"run_id": run_id}})
            self.deps.runs.set_status(run_id, RunStatus.failed,
                                      stop_reason=f"error:{type(exc).__name__}",
                                      finished_at=utcnow())
            run = self.deps.runs.get(run_id)
            self.deps.events.append(run.project_id, run.epic_key, "run_failed",
                                    {"run_id": run_id, "error": type(exc).__name__},
                                    "orchestrator")
            raise
        return await self.outcome(run_id)

    async def outcome(self, run_id: str) -> Outcome:
        snapshot = await self.app.aget_state(self.config(run_id))
        interrupts = [{"node": task.name, **(i.value if isinstance(i.value, dict) else
                                            {"value": i.value})}
                      for task in snapshot.tasks for i in task.interrupts]
        if interrupts:
            self.deps.runs.set_status(run_id, RunStatus.waiting_human)
        run = self.deps.runs.get(run_id)
        return Outcome(run_id=run_id, status=run.status, interrupts=interrupts,
                       values=dict(snapshot.values))


async def run_epic(run_id: str, deps: Deps) -> Outcome:
    async with Orchestrator(deps) as orch:
        return await orch.start(run_id)


__all__ = ["RECURSION_LIMIT", "Orchestrator", "Outcome", "create_run", "initial_state",
           "run_epic"]
