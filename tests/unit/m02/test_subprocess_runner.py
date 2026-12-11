"""T02-07: runner protocol and subprocess runner with scrubbed env and timeouts (AC-M02-08)."""

import os
import time

import pytest

from factory.core.errors import SandboxViolation
from factory.sandbox.runners.base import OutputTail, Runner, RunSpec
from factory.sandbox.runners.subprocess_runner import SubprocessRunner

PY = 'python -c "{}"'


@pytest.fixture
def runner() -> SubprocessRunner:
    return SubprocessRunner()


@pytest.fixture
def ws(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    return work


def _run(runner, ws, code, **spec):
    return runner.run(RunSpec(command=PY.format(code), tools=["python"], **spec), ws,
                      ws.parent / "out")


def test_ac_m02_08_subprocess_runner_is_a_runner(runner):
    assert isinstance(runner, Runner)
    assert runner.isolation == "subprocess"


def test_ac_m02_08_runs_and_captures_output_and_exit_code(runner, ws):
    result = _run(runner, ws, "import sys; print('hello'); sys.exit(3)")
    assert result.exit_code == 3
    assert "hello" in result.output
    assert result.duration_s >= 0


def test_ac_m02_08_cwd_is_workspace(runner, ws):
    result = _run(runner, ws, "import os; print(os.getcwd())")
    assert os.path.samefile(result.output.strip(), ws)


def test_ac_m02_08_env_is_scrubbed(runner, ws, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-FAKEtestKey0123456789abcdefABCDEF")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_FAKE0123456789abcdefghijklmnopqrstuv")
    monkeypatch.setenv("SOME_OTHER", "visible-if-leaked")
    result = _run(runner, ws, "import os; print(sorted(os.environ))")
    assert "LLM_API_KEY" not in result.output
    assert "GITHUB_TOKEN" not in result.output
    assert "SOME_OTHER" not in result.output


def test_ac_m02_08_home_and_temp_inside_workspace(runner, ws):
    result = _run(runner, ws,
                  "import os, tempfile; print(os.environ['HOME']); print(tempfile.gettempdir())")
    home, tmp = result.output.split()
    assert os.path.realpath(home).startswith(os.path.realpath(ws))
    assert os.path.realpath(tmp).startswith(os.path.realpath(ws))


def test_ac_m02_08_spec_env_is_passed(runner, ws):
    result = _run(runner, ws, "import os; print(os.environ['FOO'])", env={"FOO": "bar"})
    assert result.output.strip() == "bar"


def test_ac_m02_08_total_timeout_kills_and_raises(runner, ws):
    started = time.monotonic()
    with pytest.raises(SandboxViolation, match="time limit"):
        _run(runner, ws,
             "import time; [print('x', flush=True) or time.sleep(0.1) for _ in iter(int, 1)]",
             total_timeout_s=1.5, stall_timeout_s=30)
    assert time.monotonic() - started < 15


def test_ac_m02_08_stall_timeout_kills_and_raises(runner, ws):
    with pytest.raises(SandboxViolation, match="stalled"):
        _run(runner, ws, "import time; time.sleep(60)", total_timeout_s=60, stall_timeout_s=1)


def test_ac_m02_08_child_processes_are_killed(runner, ws):
    marker = ws / "child_alive"
    code = ("import subprocess, sys, time; "
            "subprocess.Popen([sys.executable, '-c', "
            "'import time, pathlib; time.sleep(3); pathlib.Path(\\\"child_alive\\\").touch()']); "
            "time.sleep(60)")
    with pytest.raises(SandboxViolation):
        _run(runner, ws, code, total_timeout_s=1, stall_timeout_s=30)
    time.sleep(4)
    assert not marker.exists()


def test_tool_availability(runner):
    assert runner.available(["python"])
    assert not runner.available(["definitely-not-a-real-tool-xyz"])
    assert SubprocessRunner(tool_paths={"node": "/opt/node/bin/node"}).available(["node"])


def test_target_uses_host_paths(runner, ws):
    target = runner.target(ws, ws.parent / "out")
    assert target.work == str(ws)
    assert target.pathsep == os.pathsep
    assert target.shell == ("cmd" if os.name == "nt" else "sh")


def test_output_tail_is_bounded():
    tail = OutputTail(limit=100)
    for i in range(50):
        tail.add(f"line {i:03d}\n".encode())
    text = tail.text()
    assert len(text) <= 100
    assert text.endswith("line 049\n")
