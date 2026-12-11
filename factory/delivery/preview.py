"""Preview hand-off: start the preview through `SandboxClient`, then run the smoke tests.
A failure is described for the report; it never raises and never fails the delivery."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from factory.core.redaction import redact
from factory.orchestration.deps import Deps
from factory.schemas.project import ProjectProfile
from factory.schemas.specs import Endpoint
from factory.storage.repos.deliveries import PreviewRepo

log = logging.getLogger(__name__)


@dataclass
class PreviewOutcome:
    url: str | None = None
    expires_at: datetime | None = None
    note: str | None = None
    ok: bool = False


def _safe(exc: BaseException) -> str:
    return redact(f"{type(exc).__name__}: {exc}", "log").text[:160]


def stop_previous(deps: Deps, run_id: str) -> None:
    """Re-running a delivery replaces the run's earlier preview instead of stacking."""
    repo = PreviewRepo(deps.conn)
    rows = deps.conn.execute("SELECT id FROM previews WHERE run_id = ? AND status = 'running'",
                             (run_id,)).fetchall()
    for row in rows:
        try:
            deps.sandbox.stop_preview(row["id"])
        except Exception as exc:                          # best effort, the reaper follows
            log.warning("could not stop earlier preview: %s", _safe(exc))
        repo.stop(row["id"])


def start_preview(deps: Deps, run_id: str, main: Path, profile: ProjectProfile,
                  endpoints: list[Endpoint]) -> PreviewOutcome:
    stop_previous(deps, run_id)
    try:
        handle = deps.sandbox.start_preview(main, profile, run_id)
    except Exception as exc:
        log.warning("preview did not start", extra={"run_id": run_id,
                                                    "fields": {"error": _safe(exc)}})
        return PreviewOutcome(note=f"preview did not start: {_safe(exc)}")
    try:
        PreviewRepo(deps.conn).add(handle, run_id)
    except Exception as exc:
        log.warning("preview not recorded: %s", _safe(exc))
    outcome = PreviewOutcome(url=handle.url, expires_at=handle.expires_at)
    try:
        smoke = deps.sandbox.run_smoke(handle, endpoints)
    except Exception as exc:
        outcome.note = f"smoke test could not run: {_safe(exc)}"
        return outcome
    bad = smoke.failed + smoke.errors
    if bad:
        names = ", ".join(f.test_id for f in smoke.failures[:5])
        outcome.note = f"smoke test failed ({bad} of {smoke.passed + bad})" + (
            f": {names}" if names else "")
    else:
        outcome.ok = True
        outcome.note = f"smoke test passed ({smoke.passed} checks)"
    return outcome


__all__ = ["PreviewOutcome", "start_preview", "stop_previous"]
