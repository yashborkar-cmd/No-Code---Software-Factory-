"""T02-11: violations are killed and raise SandboxViolation (AC-M02-07)."""

import shutil

import pytest

from factory.core.errors import SandboxViolation
from factory.sandbox.runners.base import RunSpec
from factory.sandbox.runners.docker_runner import DockerRunner

pytestmark = pytest.mark.docker


@pytest.fixture
def ws(tmp_path, fixtures_dir):
    work = tmp_path / "work"
    shutil.copytree(fixtures_dir / "violations", work)
    return work


def _run(runner, ws, script, **spec):
    spec.setdefault("total_timeout_s", 60)
    spec.setdefault("stall_timeout_s", 30)
    return runner.run(RunSpec(command=f"python {script}", image="python:3.12-slim",
                              labels={"factory.run": "violations"}, **spec),
                      ws, ws.parent / "out")


def test_ac_m02_07_fork_bomb_is_killed(broker, ws):
    runner = DockerRunner(broker, pids_limit=64)
    with pytest.raises(SandboxViolation, match="process limit"):
        _run(runner, ws, "fork_bomb.py")
    assert broker.list(labels={"factory.run": "violations"}) == []


def test_ac_m02_07_memory_hog_is_killed(broker, ws):
    runner = DockerRunner(broker, memory_mb=128)
    with pytest.raises(SandboxViolation, match="memory limit"):
        _run(runner, ws, "memory_hog.py")


def test_ac_m02_07_time_limit(broker, ws):
    with pytest.raises(SandboxViolation, match="time limit"):
        _run(DockerRunner(broker), ws, "busy_loop.py", total_timeout_s=3)


def test_ac_m02_07_escape_write(broker, ws):
    with pytest.raises(SandboxViolation, match="outside /work and /out"):
        _run(DockerRunner(broker), ws, "escape_write.py")
