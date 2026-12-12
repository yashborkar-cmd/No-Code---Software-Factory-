"""T02-15: reaper decisions (AC-M02-13), with a fake broker."""

import os
import time
from datetime import UTC, datetime, timedelta

from factory.sandbox.broker import ContainerInfo
from factory.sandbox.reaper import Reaper

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


class FakeBroker:
    def __init__(self, containers, images=(), created=None):
        self.containers = {c.id: c for c in containers}
        self.images = set(images)
        self.created = created or {}
        self.removed: list[str] = []

    def list(self, labels=None, kind=None):
        items = list(self.containers.values())
        if kind:
            items = [c for c in items if c.labels.get("factory.kind") == kind]
        for key, value in (labels or {}).items():
            items = [c for c in items if c.labels.get(key) == value]
        return items

    def inspect(self, container_id):
        return {"Created": self.created.get(container_id, "2026-12-11T11:00:00.000000Z")}

    def remove(self, container_id):
        self.removed.append(container_id)
        self.containers.pop(container_id, None)

    def list_images(self, kind):
        return sorted(self.images)

    def remove_image(self, tag):
        self.images.discard(tag)


class FakePreviews:
    def __init__(self, broker):
        self.broker = broker
        self.stopped = []

    def stop_expired(self, now):
        return []

    def stop(self, preview_id, container_id=None):
        self.stopped.append(preview_id)
        self.broker.remove(container_id)


def _c(cid, kind, run, status="exited", **labels):
    return ContainerInfo(id=cid, labels={"factory.kind": kind, "factory.run": run, **labels},
                         status=status, ports={})


STATES = {"r-active": "active", "r-done": "finished"}


def _reaper(broker, **kwargs):
    return Reaper(broker, FakePreviews(broker), STATES.get, **kwargs)


def test_ac_m02_13_removes_containers_of_finished_and_unknown_runs():
    broker = FakeBroker([_c("a", "test", "r-active"), _c("b", "test", "r-done"),
                         _c("c", "install", "r-ghost"), _c("d", "network", "r-done")])
    report = _reaper(broker).reap(NOW)
    assert sorted(report.containers_removed) == ["b", "c"]
    assert set(broker.containers) == {"a", "d"}


def test_ac_m02_13_running_container_inside_grace_is_kept():
    young = "2026-12-11T11:59:00.000000Z"
    old = "2026-12-11T10:00:00.000000Z"
    broker = FakeBroker([_c("young", "test", "r-ghost", status="running"),
                         _c("old", "test", "r-ghost", status="running")],
                        created={"young": young, "old": old})
    report = _reaper(broker, grace_s=900).reap(NOW)
    assert report.containers_removed == ["old"]


def test_ac_m02_13_orphan_preview_is_stopped_with_its_image():
    broker = FakeBroker([_c("p", "preview", "r-done", status="running",
                            **{"factory.preview_id": "pv-aaa"})],
                        images={"factory-preview-pv-aaa", "factory-preview-pv-bbb"})
    reaper = _reaper(broker)
    report = reaper.reap(NOW)
    assert reaper.previews.stopped == ["pv-aaa"]
    assert sorted(report.images_removed) == ["factory-preview-pv-aaa", "factory-preview-pv-bbb"]


def test_ac_m02_13_preview_of_active_run_and_its_image_are_kept():
    broker = FakeBroker([_c("p", "preview", "r-active", status="running",
                            **{"factory.preview_id": "pv-aaa"})],
                        images={"factory-preview-pv-aaa"})
    report = _reaper(broker).reap(NOW)
    assert report.containers_removed == [] and report.images_removed == []


def test_ac_m02_13_old_task_workspaces_of_finished_runs(tmp_path):
    root = tmp_path / "workspaces"
    for run in ("r-done", "r-active", "r-new-done"):
        (root / "p1" / "runs" / run / "tasks" / "T1").mkdir(parents=True)
    day_old = time.time() - 2 * 86400
    for run in ("r-done", "r-active"):
        os.utime(root / "p1" / "runs" / run / "tasks", (day_old, day_old))
    states = {**STATES, "r-new-done": "finished"}
    broker = FakeBroker([])
    reaper = Reaper(broker, FakePreviews(broker), states.get, workspaces_root=root)
    report = reaper.reap(datetime.now(UTC))
    assert report.workspaces_deleted == ["p1/runs/r-done/tasks"]
    assert not (root / "p1" / "runs" / "r-done" / "tasks").exists()
    assert (root / "p1" / "runs" / "r-active" / "tasks").exists()
    assert (root / "p1" / "runs" / "r-new-done" / "tasks").exists()


def test_ac_m02_13_reap_is_idempotent():
    broker = FakeBroker([_c("b", "test", "r-done")])
    reaper = _reaper(broker)
    assert reaper.reap(NOW).containers_removed == ["b"]
    second = reaper.reap(NOW + timedelta(minutes=1))
    assert second.containers_removed == [] and second.images_removed == []


def test_run_state_from_db(tmp_path):
    from factory.sandbox.reaper import run_state_from_db
    from factory.schemas import Project, ProjectSource, utcnow
    from factory.schemas.runs import Run
    from factory.storage.migrate import open_database
    from factory.storage.repos.projects import ProjectRepo
    from factory.storage.repos.runs import RunRepo

    db = tmp_path / "factory.db"
    conn = open_database(db)
    ProjectRepo(conn).create(Project(id="p1", key="LM", name="x",
                                     source=ProjectSource(kind="new"), created_at=utcnow()))
    for run_id, status in (("r1", "running"), ("r2", "done")):
        RunRepo(conn).create(Run(id=run_id, project_id="p1", epic_key="LM-1",
                                 strategy="adaptive", preset="lean", status=status,
                                 stop_reason=None, started_at=utcnow(), finished_at=None))
    conn.close()
    state = run_state_from_db(db)
    assert (state("r1"), state("r2"), state("nope")) == ("active", "finished", None)


def test_scope_limits_what_is_reaped():
    broker = FakeBroker([_c("mine", "test", "r-done", **{"factory.project": "p1"}),
                         _c("other", "test", "r-done", **{"factory.project": "p2"})])
    report = _reaper(broker, scope={"factory.project": "p1"}).reap(NOW)
    assert report.containers_removed == ["mine"]


def test_a_container_that_vanishes_during_the_pass_is_skipped_not_fatal():
    """A step ends and removes its own container between the listing and the inspect."""
    class NotFound(Exception):
        pass

    class Gone(FakeBroker):
        def inspect(self, container_id):
            raise NotFound("No such container")

    broker = Gone([ContainerInfo(id="c1", labels={"factory.kind": "test", "factory.run": "r1"},
                                 status="running", ports={})])
    reaper = Reaper(broker, FakePreviews(broker), lambda run_id: "finished", grace_s=60)
    assert reaper.reap(NOW).containers_removed == []
