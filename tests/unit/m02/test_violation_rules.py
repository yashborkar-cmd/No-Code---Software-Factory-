"""T02-11: how the Docker runner classifies a finished container (no Docker)."""

from factory.sandbox.runners.docker_runner import DockerRunner


class _NoBroker:
    pass


def _after(code, oom, output):
    return DockerRunner(_NoBroker(), memory_mb=256, pids_limit=64)._after(code, oom, output)


def test_ac_m02_07_oom_flag():
    assert "memory limit of 256 MB" in _after(137, True, "")


def test_ac_m02_07_kernel_kill_code():
    assert "memory limit" in _after(137, False, "Killed")


def test_ac_m02_07_fork_failure_messages():
    assert "process limit of 64" in _after(1, False, "sh: 1: Cannot fork")
    assert "process limit" in _after(1, False,
                                     "BlockingIOError: [Errno 11] Resource temporarily unavailable")
    assert "process limit" in _after(1, False, "bash: fork: retry: Resource temporarily "
                                               "unavailable")


def test_ac_m02_07_read_only_write():
    assert "outside /work and /out" in _after(1, False, "OSError: [Errno 30] Read-only file "
                                                        "system: '/etc/x'")


def test_normal_failures_are_not_violations():
    assert _after(1, False, "AssertionError: assert 1 == 2") is None
    assert _after(0, False, "ok") is None
