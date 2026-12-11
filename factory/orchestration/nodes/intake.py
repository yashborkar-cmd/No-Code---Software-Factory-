"""`intake` (run starts) and `onboard_check` (profile and run workspace ready)."""

from __future__ import annotations

import asyncio

from factory.core.errors import ContractError
from factory.orchestration.runtime import RunContext, node
from factory.schemas.project import ProjectMode
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import TicketStatus


class IntakeNodes:
    deps: object

    @node
    async def intake(self, rc: RunContext) -> dict:
        run = rc.deps.runs.get(rc.run_id)
        if run is None:
            raise ContractError(f"unknown run {rc.run_id}")
        rc.deps.runs.set_status(rc.run_id, RunStatus.running)
        rc.deps.tickets.walk(rc.epic_key, TicketStatus.in_progress, "run started")
        rc.event("run_started", strategy=run.strategy.value, preset=run.preset.value)
        return {}

    @node
    async def onboard_check(self, rc: RunContext) -> dict:
        """Use the cached profile when the project's `base/` is there; otherwise onboard
        (M03) first. Then copy `base/` to the run's `main/`."""
        project = rc.deps.projects.get(rc.project_id)
        if project is None:
            raise ContractError(f"unknown project {rc.project_id}")
        profile = rc.deps.projects.get_profile(rc.project_id)
        if profile is None or not rc.ws.base.is_dir():
            profile = rc.deps.onboard_project(project)
        await asyncio.to_thread(rc.ws.ensure_main)
        labels = ["unverified"] if profile.mode == ProjectMode.unverified else []
        if labels:
            rc.deps.tickets.mark(rc.epic_key, "unverified")
        return {"profile_ref": profile.fingerprint, "source_kind": project.source.kind.value,
                "labels": labels}


__all__ = ["IntakeNodes"]
