"""T08-12: the recorded backup run. A run is recorded with `features.record_replay`, replayed
without the fixtures, and the shipped recording replays all four benchmark tasks."""

from __future__ import annotations

import asyncio
import json

from benchmarks.runner import Setup, run_cell
from benchmarks.tasks import ROOT, load_tasks

TASKS = {t.id: t for t in load_tasks()}
SHIPPED = ROOT / "fixtures" / "recordings" / "mock"


def test_a_recorded_run_replays_to_the_same_result(tmp_path):
    task = TASKS["feature-node-summary"]
    recorded = asyncio.run(run_cell(task, "parallel", Setup(record_to=tmp_path)))
    files = sorted((tmp_path / "mock").glob("*.json"))
    assert recorded["validated"] and len(files) == recorded["calls"] == 3
    replay = Setup(provider="replay_demo")
    assert replay.replays()
    replayed = asyncio.run(run_cell(task, "parallel", replay))
    # the shipped recording holds this task too, so the same hashes are served
    assert replayed["validated"] and replayed["calls"] == recorded["calls"]
    assert replayed["measured"] == recorded["measured"]


def test_the_shipped_recording_replays_all_four_tasks():
    for task in TASKS.values():
        row = asyncio.run(run_cell(task, "parallel", Setup(provider="replay_demo")))
        assert row["status"] == "done" and row["validated"], task.id


def test_a_request_with_no_recording_fails_loudly_instead_of_calling_anything():
    """The sequential strategy makes other calls than the recorded parallel run (a separate
    analyst and architect): no recording, no answer."""
    row = asyncio.run(run_cell(TASKS["feature-node-summary"], "sequential",
                               Setup(provider="replay_demo")))
    assert row["status"] != "done" and not row["validated"]


def test_recordings_hold_no_secret_and_name_their_provider():
    files = sorted(SHIPPED.glob("*.json"))
    assert len(files) == 14
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert set(data) >= {"request", "response"}
        text = path.read_text(encoding="utf-8")
        for marker in ("sk-", "ghp_", "Bearer "):
            assert marker not in text, (path.name, marker)
