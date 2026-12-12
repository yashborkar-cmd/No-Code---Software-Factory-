"""Reaper: every 60 s, clean up what runs leave behind. Idempotent.

- Stop previews past their `factory.expires_at` label.
- Remove `factory.*` containers whose run is finished or unknown. A container that is
  still running and younger than the grace period is left alone, so the reaper never kills
  a step that is in the middle of its own timeout.
- Remove preview images whose preview container is gone.
- Delete task workspaces (`<workspaces>/<project>/runs/<run>/tasks`) of finished runs
  that are older than a day.
"""

from __future__ import annotations

import logging
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from factory.sandbox.broker import DockerBroker
from factory.sandbox.preview import PreviewManager

log = logging.getLogger(__name__)

ACTIVE = {"queued", "running", "waiting_human"}
FINISHED = {"done", "partial", "failed"}
REAPED_KINDS = {"test", "install", "preview"}

# run id -> "active", "finished" or None (unknown)
RunState = Callable[[str], str | None]


def run_state_from_db(db_path: Path | None = None) -> RunState:
    """Run states from the factory database (M00's RunRepo)."""
    from factory.storage.migrate import open_database
    from factory.storage.repos.runs import RunRepo

    def state(run_id: str) -> str | None:
        conn = open_database(db_path)
        try:
            run = RunRepo(conn).get(run_id)
        finally:
            conn.close()
        if run is None:
            return None
        return "active" if run.status.value in ACTIVE else "finished"

    return state


@dataclass
class ReapReport:
    previews_stopped: list[str] = field(default_factory=list)
    containers_removed: list[str] = field(default_factory=list)
    images_removed: list[str] = field(default_factory=list)
    workspaces_deleted: list[str] = field(default_factory=list)


def _created(attrs: dict) -> float:
    text = (attrs.get("Created") or "").rstrip("Z")
    try:
        return datetime.fromisoformat(text[:26]).replace(tzinfo=UTC).timestamp()
    except ValueError:
        return 0.0


class Reaper:
    def __init__(self, broker: DockerBroker, previews: PreviewManager, run_state: RunState,
                 *, workspaces_root: Path | None = None, grace_s: float = 900,
                 workspace_age_s: float = 86400,
                 scope: dict[str, str] | None = None) -> None:
        self.broker = broker
        self.previews = previews
        self.run_state = run_state
        self.workspaces_root = Path(workspaces_root) if workspaces_root else None
        self.grace_s = grace_s
        self.workspace_age_s = workspace_age_s
        self.scope = scope or {}            # only containers with these labels (tests)

    def reap(self, now: datetime | None = None) -> ReapReport:
        moment = now or datetime.now(UTC)
        report = ReapReport(previews_stopped=self.previews.stop_expired(moment))
        states: dict[str, str | None] = {}

        def state(run_id: str) -> str | None:
            if run_id not in states:
                states[run_id] = self.run_state(run_id) if run_id else None
            return states[run_id]

        for container in self.broker.list(labels=self.scope):
            kind = container.labels.get("factory.kind")
            if kind not in REAPED_KINDS or state(container.labels.get("factory.run", "")) \
                    == "active":
                continue
            try:
                if container.status in {"created", "running", "restarting"} and kind != "preview":
                    age = moment.timestamp() - _created(self.broker.inspect(container.id))
                    if age < self.grace_s:
                        continue
                preview_id = container.labels.get("factory.preview_id", "")
                if kind == "preview" and preview_id.startswith("pv-"):
                    self.previews.stop(preview_id, container_id=container.id)
                else:
                    self.broker.remove(container.id)
            except Exception as exc:
                if type(exc).__name__ == "NotFound":     # removed by its owner since the listing
                    continue
                raise
            report.containers_removed.append(container.id)

        alive = {c.labels.get("factory.preview_id") for c in self.broker.list(kind="preview")}
        for image_tag in self.broker.list_images(kind="preview-image"):
            preview_id = image_tag.removeprefix("factory-preview-")
            if preview_id not in alive:
                self.broker.remove_image(image_tag)
                report.images_removed.append(image_tag)

        if self.workspaces_root:
            report.workspaces_deleted = self._old_workspaces(moment, state)
        if any(vars(report).values()):
            log.info("reaper cleaned up", extra={"fields": {
                k: len(v) for k, v in vars(report).items()}})
        return report

    def _old_workspaces(self, moment: datetime, state: RunState) -> list[str]:
        assert self.workspaces_root is not None
        deleted = []
        for tasks in self.workspaces_root.glob("*/runs/*/tasks"):
            run_id = tasks.parent.name
            if state(run_id) != "finished":
                continue
            age = moment.timestamp() - tasks.stat().st_mtime
            if age < self.workspace_age_s:
                continue
            if tasks.is_symlink() or not tasks.resolve().is_relative_to(
                    self.workspaces_root.resolve()):
                continue
            shutil.rmtree(tasks, ignore_errors=True)
            deleted.append(tasks.relative_to(self.workspaces_root).as_posix())
        return deleted

    def loop(self, stop: threading.Event, interval_s: float = 60) -> None:
        while not stop.is_set():
            try:
                self.reap()
            except Exception:  # a failed pass is logged and retried on the next tick
                log.exception("reaper pass failed")
            stop.wait(interval_s)


def remote_loop(client, stop: threading.Event, interval_s: float = 60) -> None:
    """The compose reaper: ask the broker to run a pass every `interval_s` seconds. This
    process has no Docker socket; the broker does the cleaning."""
    while not stop.is_set():
        try:
            client.reap()
        except Exception as exc:        # broker down or restarting: retry on the next tick
            log.warning("reaper pass via the broker failed: %s", type(exc).__name__)
        stop.wait(interval_s)


def main() -> None:  # pragma: no cover - process entry point (M08's compose reaper)
    from factory.core.logging import setup_logging
    from factory.core.policy import PolicyStore
    from factory.core.settings import get_settings

    setup_logging()
    settings = get_settings()
    if settings.factory_broker_url:
        from factory.sandbox.service.client import BrokerClient

        remote_loop(BrokerClient(settings.factory_broker_url, settings.factory_workspaces_dir),
                    threading.Event())
        return
    policy = PolicyStore(settings.factory_config_dir / "policy.yaml").get()
    broker = DockerBroker()
    from factory.sandbox.profiles import LanguageRegistry

    previews = PreviewManager(broker, LanguageRegistry(settings.factory_config_dir,
                                                       policy.features), policy)
    Reaper(broker, previews, run_state_from_db(),
           workspaces_root=settings.factory_workspaces_dir,
           grace_s=policy.timeouts.sandbox_total_s + 60).loop(threading.Event())


if __name__ == "__main__":  # pragma: no cover
    main()
