"""The worker process: `python -m factory.orchestration.worker`.

Claims jobs from the SQLite `JobQueue` and runs them as asyncio tasks:

- `onboard`  -> M03 `onboard()` for the project;
- `run_epic` -> start the run's LangGraph thread;
- `resume`   -> resume the thread with the alert answer (or a plain retry after alert 4);
- `preview`  -> start a local preview of the run's `main/` (M02);
- `cleanup`  -> remove task workspaces of a finished run;
- `push_branch`, `write_back` -> M07 `handle_job` (opt-in delivery actions).

An unknown job kind fails the job instead of marking it done.

At most `concurrency.max_epics` runs at once. A sweeper applies alert defaults after their
deadlines (and answers alert 4 with `retry` once `provider_check` passes). On start-up,
runs left `running` by a killed worker resume from their last checkpoint. Shutdown is
graceful: no new claims, running jobs finish (or resume after the next start).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import signal
import socket
from collections.abc import Awaitable

from factory.core.ids import new_id
from factory.orchestration.alerts import RETRY, AlertService
from factory.orchestration.deps import Deps
from factory.orchestration.runner import Orchestrator
from factory.orchestration.workspaces import RunWorkspace
from factory.schemas.alerts import AlertKind
from factory.schemas.common import utcnow
from factory.schemas.runs import Job, JobKind, RunStatus
from factory.storage.repos import PreviewRepo

log = logging.getLogger(__name__)
RUN_KINDS = (JobKind.run_epic, JobKind.resume)
FINISHED = (RunStatus.done, RunStatus.partial, RunStatus.failed)
HEARTBEAT_S = 60.0


def restore_budget(deps: Deps, run_id: str) -> None:
    """After a restart, the run's budget continues from what it already spent."""
    tracker = getattr(deps.gateway, "budget", None)
    run = deps.runs.get(run_id)
    if tracker is None or run is None or tracker.known(run_id):
        return
    records = deps.usage.for_run(run_id)
    totals = deps.usage.totals(records) if records else {}
    tokens = (totals.get("input_tokens") or 0) + (totals.get("output_tokens") or 0)
    elapsed = max(0.0, (utcnow() - run.started_at).total_seconds())
    tracker.start(run_id, elapsed_s=elapsed, tokens=tokens, calls=len(records),
                  cost_usd=totals.get("cost_usd") or 0.0)


class Worker:
    def __init__(self, deps: Deps, worker_id: str | None = None, *, poll_s: float = 1.0,
                 sweep_every_s: float = 30.0) -> None:
        self.deps = deps
        self.worker_id = worker_id or f"{socket.gethostname()}-{new_id()[:8]}"
        self.poll_s = poll_s
        self.sweep_every_s = sweep_every_s
        self.orch = Orchestrator(deps)
        self.active: dict[str, asyncio.Task] = {}      # job id or "run:<id>" -> task
        self.active_runs: set[str] = set()
        self.stopping = asyncio.Event()
        self._last_sweep = 0.0

    @property
    def max_epics(self) -> int:
        return self.deps.policy.concurrency.max_epics

    # ---- lifecycle ---------------------------------------------------------------------
    async def __aenter__(self) -> Worker:
        await self.orch.__aenter__()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.orch.__aexit__(*exc)

    async def startup(self) -> list[str]:
        """Resume runs a killed worker left `running` (from their last checkpoint)."""
        resumed = []
        for run in self.deps.runs.list_by_status(RunStatus.running):
            if run.id in self.active_runs:
                continue
            log.info("resuming run after restart", extra={"fields": {"run_id": run.id}})
            self._spawn(f"run:{run.id}", run.id, self._resume_after_restart(run.id))
            resumed.append(run.id)
        return resumed

    async def run_forever(self) -> None:
        await self.startup()
        while not self.stopping.is_set():
            await self.tick()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.stopping.wait(), self.poll_s)
        await self.drain()

    async def run_until_idle(self, timeout_s: float = 120.0) -> None:
        """Start up, then process jobs until the queue is empty and nothing runs (tests)."""
        async def loop() -> None:
            await self.startup()
            while True:
                await self.tick(force_sweep=True)
                if not self.active and not self.deps.jobs.list("queued"):
                    return
                await asyncio.sleep(0.01)
        await asyncio.wait_for(loop(), timeout_s)

    async def drain(self) -> None:
        if self.active:
            await asyncio.gather(*self.active.values(), return_exceptions=True)

    def stop(self) -> None:
        self.stopping.set()

    # ---- one tick ------------------------------------------------------------------------
    async def tick(self, *, force_sweep: bool = False) -> None:
        self._reap_finished()
        now = asyncio.get_running_loop().time()
        if force_sweep or now - self._last_sweep >= self.sweep_every_s:
            self._last_sweep = now
            await self.sweep()
        while not self.stopping.is_set():
            kinds = list(JobKind) if len(self.active_runs) < self.max_epics else [
                k for k in JobKind if k not in RUN_KINDS]
            job = self.deps.jobs.claim(self.worker_id, kinds=kinds)
            if job is None:
                return
            self._start_job(job)

    async def sweep(self) -> None:
        svc = AlertService(self.deps)
        svc.sweep()
        if self.deps.provider_check is None:
            return
        waiting = [a for a in self.deps.alerts.list_open()
                   if a.kind == AlertKind.provider_failure]
        if waiting and await self.deps.provider_check():
            for alert in waiting:
                svc.answer(alert.id, RETRY)

    def _reap_finished(self) -> None:
        for key, task in list(self.active.items()):
            if task.done():
                self.active.pop(key)
                if not task.cancelled() and task.exception() is not None:
                    log.error("job failed: %s", type(task.exception()).__name__)

    def _spawn(self, key: str, run_id: str | None, coro: Awaitable) -> None:
        if run_id:
            self.active_runs.add(run_id)

        async def wrapped() -> None:
            try:
                await coro
            finally:
                if run_id:
                    self.active_runs.discard(run_id)
        self.active[key] = asyncio.create_task(wrapped())

    def _start_job(self, job: Job) -> None:
        run_id = job.payload.get("run_id")
        if job.kind in RUN_KINDS and run_id in self.active_runs:
            # the run is already being resumed here (after a restart): nothing to add
            self.deps.jobs.complete(job.id, self.worker_id)
            return
        self._spawn(job.id, run_id if job.kind in RUN_KINDS else None, self._run_job(job))

    # ---- jobs --------------------------------------------------------------------------
    async def _heartbeat(self, job: Job) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            self.deps.jobs.heartbeat(job.id, self.worker_id)

    async def _run_job(self, job: Job) -> None:
        beat = asyncio.create_task(self._heartbeat(job))
        try:
            await self.handle(job)
        except Exception as exc:
            log.exception("job %s failed", getattr(job.kind, "value", job.kind))
            self.deps.jobs.fail(job.id, self.worker_id,
                                payload={**job.payload, "error": type(exc).__name__})
            return
        finally:
            beat.cancel()
        self.deps.jobs.complete(job.id, self.worker_id)

    async def handle(self, job: Job) -> None:
        payload = job.payload
        if job.kind == JobKind.onboard:
            project = self.deps.projects.get(payload["project_id"])
            self.deps.onboard_project(project)
        elif job.kind == JobKind.run_epic:
            run = self.deps.runs.get(payload["run_id"])
            if run is None or run.status in FINISHED:
                return                    # a stale job of a run finished elsewhere
            restore_budget(self.deps, run.id)
            await self.orch.start(run.id)
        elif job.kind == JobKind.resume:
            await self._resume(payload["run_id"], payload.get("answer"))
        elif job.kind == JobKind.preview:
            await self._preview(payload["run_id"])
        elif job.kind == JobKind.cleanup:
            self._cleanup(payload["run_id"])
        elif job.kind in (JobKind.push_branch, JobKind.write_back):
            # M07 owns these; database writes stay on this (event-loop) thread
            from factory.delivery.jobs import handle_job

            if not handle_job(job, self.deps):
                raise ValueError(f"delivery job not handled: {job.kind.value}")
        else:
            raise ValueError(f"unknown job kind: {job.kind}")

    async def _resume(self, run_id: str, answer: str | None) -> None:
        restore_budget(self.deps, run_id)
        run = self.deps.runs.get(run_id)
        if run is None or run.status in FINISHED:
            return
        self.deps.runs.set_status(run_id, RunStatus.running)
        await self.orch.resume(run_id, answer)

    async def _resume_after_restart(self, run_id: str) -> None:
        restore_budget(self.deps, run_id)
        await self.orch.resume(run_id)

    async def _preview(self, run_id: str) -> None:
        run = self.deps.runs.get(run_id)
        profile = self.deps.projects.get_profile(run.project_id)
        ws = RunWorkspace(self.deps.workspaces_root, run.project_id, run_id)
        handle = await asyncio.to_thread(self.deps.sandbox.start_preview, ws.main, profile,
                                         run_id)
        PreviewRepo(self.deps.conn).add(handle, run_id)

    def _cleanup(self, run_id: str) -> None:
        run = self.deps.runs.get(run_id)
        if run is None or run.status not in FINISHED:
            return
        ws = RunWorkspace(self.deps.workspaces_root, run.project_id, run_id)
        for folder in (ws.run_dir / "tasks", ws.run_dir / "quarantine"):
            shutil.rmtree(folder, ignore_errors=True)


async def serve(deps: Deps) -> None:
    async with Worker(deps) as worker:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, worker.stop)
            except (NotImplementedError, RuntimeError):       # Windows
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(worker.stop))
        log.info("worker started", extra={"fields": {"worker": worker.worker_id}})
        await worker.run_forever()


def main() -> None:
    from factory.core.logging import setup_logging
    from factory.orchestration.deps import build_deps

    setup_logging()
    asyncio.run(serve(build_deps()))


if __name__ == "__main__":
    main()


__all__ = ["Worker", "main", "restore_budget", "serve"]
