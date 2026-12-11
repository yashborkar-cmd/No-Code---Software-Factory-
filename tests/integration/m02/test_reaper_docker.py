"""T02-15: the reaper removes orphaned labelled containers and expired previews
(AC-M02-13), with real containers."""

import time
import uuid

import pytest

from factory.core.policy import load_policy
from factory.sandbox.broker import ContainerConfig
from factory.sandbox.preview import PreviewManager
from factory.sandbox.profiles import LanguageRegistry
from factory.sandbox.reaper import Reaper

from .conftest import CONFIG_DIR

pytestmark = pytest.mark.docker


def _sleeper(broker, **labels):
    return broker.start(ContainerConfig(image="python:3.12-slim", command=["sleep", "300"],
                                        labels=labels))


def test_ac_m02_13_reaper_with_real_containers(broker):
    tag = uuid.uuid4().hex[:8]
    active_run, ghost_run = f"r-active-{tag}", f"r-ghost-{tag}"
    policy = load_policy(CONFIG_DIR / "policy.yaml")
    previews = PreviewManager(broker, LanguageRegistry(CONFIG_DIR, policy.features), policy)
    # Scoped to this test's project, so the reaper cannot touch other runs on the daemon.
    scope = {"factory.project": f"reaper-{tag}"}
    orphan = _sleeper(broker, **scope, **{"factory.kind": "test", "factory.run": ghost_run})
    kept = _sleeper(broker, **scope, **{"factory.kind": "test", "factory.run": active_run})
    expired = _sleeper(broker, **scope, **{"factory.kind": "preview", "factory.run": active_run,
                                  "factory.preview_id": f"pv-{tag}",
                                  "factory.expires_at": f"{time.time() - 5:.3f}"})
    try:
        reaper = Reaper(broker, previews, {active_run: "active"}.get, grace_s=0, scope=scope)
        report = reaper.reap()
        assert f"pv-{tag}" in report.previews_stopped
        assert orphan in report.containers_removed
        remaining = {c.id for c in broker.list(labels={"factory.run": active_run})}
        remaining |= {c.id for c in broker.list(labels={"factory.run": ghost_run})}
        assert remaining == {kept}
        assert expired not in remaining
        assert reaper.reap().containers_removed == []      # idempotent
    finally:
        for cid in (orphan, kept, expired):
            broker.remove(cid)
