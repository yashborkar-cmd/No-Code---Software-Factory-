"""T02-09: Docker runner limits, no network, stall timeout, labels (AC-M02-06)."""

import pytest

from factory.core.errors import SandboxViolation
from factory.sandbox.runners.base import RunSpec
from factory.sandbox.runners.docker_runner import DockerRunner

pytestmark = pytest.mark.docker

IMAGE = "python:3.12-slim"


@pytest.fixture
def runner(broker) -> DockerRunner:
    return DockerRunner(broker)


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "work").mkdir()
    return tmp_path / "work"


def _run(runner, ws, command, **spec):
    spec.setdefault("labels", {"factory.run": "test-run", "factory.project": "p1",
                               "factory.ticket": "LM-1"})
    return runner.run(RunSpec(command=command, image=IMAGE, **spec), ws, ws.parent / "out")


def test_ac_m02_06_container_config_is_locked_down(runner, ws):
    result = _run(runner, ws, "echo hello")
    assert result.exit_code == 0 and "hello" in result.output
    host = runner.last_inspect["HostConfig"]
    config = runner.last_inspect["Config"]
    assert host["NetworkMode"] == "none"
    assert host["ReadonlyRootfs"] is True
    assert host["CapDrop"] == ["ALL"]
    assert "no-new-privileges" in host["SecurityOpt"]
    assert host["PidsLimit"] == 256
    assert host["Memory"] == 1024 * 1024 * 1024
    assert host["MemorySwap"] == host["Memory"]
    assert host["NanoCpus"] == 1_000_000_000
    assert "/tmp" in host["Tmpfs"]
    assert config["User"] == "1000:1000"
    assert config["WorkingDir"] == "/work"
    assert config["Labels"]["factory.kind"] == "test"
    assert config["Labels"]["factory.run"] == "test-run"
    assert config["Labels"]["factory.ticket"] == "LM-1"
    targets = {m["Destination"]: m["RW"] for m in runner.last_inspect["Mounts"]}
    assert targets == {"/work": True, "/out": True}


def test_ac_m02_06_container_is_removed(runner, ws, broker):
    _run(runner, ws, "true")
    container_id = runner.last_inspect["Id"]
    assert all(c.id != container_id for c in broker.list())


def test_ac_m02_06_no_network(runner, ws):
    code = ("import socket\ntry:\n socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
            " print('CONNECTED')\nexcept OSError as e:\n print('BLOCKED', e)")
    (ws / "net.py").write_text(code, encoding="utf-8")
    result = _run(runner, ws, "python net.py")
    assert "BLOCKED" in result.output and "CONNECTED" not in result.output


def test_ac_m02_06_workspace_and_out_are_writable(runner, ws):
    result = _run(runner, ws, "echo a > /work/a.txt && echo b > /out/b.txt && id -u")
    assert result.exit_code == 0 and result.output.strip() == "1000"
    assert (ws / "a.txt").read_text().strip() == "a"
    assert (ws.parent / "out" / "b.txt").read_text().strip() == "b"


def test_ac_m02_06_write_outside_is_a_violation(runner, ws):
    with pytest.raises(SandboxViolation, match="outside /work and /out"):
        _run(runner, ws, "echo x > /etc/evil")


def test_ac_m02_06_stall_timeout(runner, ws):
    with pytest.raises(SandboxViolation, match="stalled"):
        _run(runner, ws, "sleep 60", stall_timeout_s=2, total_timeout_s=60)


def test_ac_m02_06_total_timeout(runner, ws):
    with pytest.raises(SandboxViolation, match="time limit"):
        _run(runner, ws, "while true; do echo tick; sleep 0.2; done", stall_timeout_s=30,
             total_timeout_s=3)


def test_ac_m02_06_exit_code_and_env(runner, ws):
    result = _run(runner, ws, 'echo "$FOO"; exit 4', env={"FOO": "bar"})
    assert result.exit_code == 4 and result.output.strip() == "bar"
    assert result.network == "none"
