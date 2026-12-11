"""T00-17 / AC-M00-08: atomic job claims and stale-lock reclaim."""

import threading
from datetime import timedelta
from pathlib import Path

from factory.schemas import JobKind, utcnow
from factory.storage.db import connect, dt_to_str
from factory.storage.repos.jobs import JobQueue


def test_ac_m00_08_claims_oldest_first(tmp_db) -> None:
    queue = JobQueue(tmp_db)
    first = queue.enqueue(JobKind.onboard, {"project_id": "p1"})
    second = queue.enqueue(JobKind.run_epic, {"run_id": "r1"})
    claimed = queue.claim("w1")
    assert claimed.id == first.id
    assert (claimed.status, claimed.locked_by, claimed.attempts) == ("running", "w1", 1)
    assert queue.claim("w2").id == second.id
    assert queue.claim("w3") is None


def test_ac_m00_08_never_same_job_twice(db_path: Path, tmp_db) -> None:
    queue = JobQueue(tmp_db)
    created = {queue.enqueue(JobKind.run_epic, {"n": i}).id for i in range(40)}
    claimed: list[tuple[str, str]] = []
    lock = threading.Lock()
    errors: list[Exception] = []

    def worker(name: str) -> None:
        conn = connect(db_path)
        q = JobQueue(conn)
        try:
            while (job := q.claim(name)) is not None:
                with lock:
                    claimed.append((job.id, name))
        except Exception as exc:
            errors.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    ids = [job_id for job_id, _ in claimed]
    assert len(ids) == len(set(ids)) == 40
    assert set(ids) == created


def test_ac_m00_08_stale_lock_reclaimable(tmp_db) -> None:
    queue = JobQueue(tmp_db)
    job = queue.enqueue(JobKind.run_epic)
    queue.claim("w1", stale_after_s=60)
    assert queue.claim("w2", stale_after_s=60) is None
    old = dt_to_str(utcnow() - timedelta(seconds=120))
    tmp_db.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (old, job.id))
    reclaimed = queue.claim("w2", stale_after_s=60)
    assert reclaimed.id == job.id
    assert reclaimed.locked_by == "w2"
    assert reclaimed.attempts == 2
    # the old worker lost its lock
    assert not queue.heartbeat(job.id, "w1")
    assert not queue.complete(job.id, "w1")
    assert queue.complete(job.id, "w2")
    assert queue.get(job.id).status == "done"


def test_heartbeat_keeps_lock_fresh(tmp_db) -> None:
    queue = JobQueue(tmp_db)
    job = queue.enqueue(JobKind.preview)
    queue.claim("w1", stale_after_s=60)
    old = dt_to_str(utcnow() - timedelta(seconds=120))
    tmp_db.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (old, job.id))
    assert queue.heartbeat(job.id, "w1")
    assert queue.claim("w2", stale_after_s=60) is None


def test_fail_and_requeue(tmp_db) -> None:
    queue = JobQueue(tmp_db)
    job = queue.enqueue(JobKind.resume, {"alert_id": "a1"})
    queue.claim("w1")
    assert queue.fail(job.id, "w1", requeue=True, payload={"alert_id": "a1", "retry": 1})
    requeued = queue.get(job.id)
    assert (requeued.status, requeued.locked_by, requeued.payload["retry"]) == ("queued", None, 1)
    queue.claim("w2")
    assert queue.fail(job.id, "w2")
    assert queue.get(job.id).status == "failed"
    assert queue.list("failed")[0].id == job.id


def test_claim_filters_by_kind(tmp_db) -> None:
    queue = JobQueue(tmp_db)
    queue.enqueue(JobKind.cleanup)
    preview = queue.enqueue(JobKind.preview)
    assert queue.claim("w1", kinds=[JobKind.preview]).id == preview.id
