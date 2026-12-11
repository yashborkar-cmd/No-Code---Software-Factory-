"""T02-12: LocalSandbox implements SandboxClient; subprocess fallback end to end
(AC-M02-08). The Docker side of AC-M02-02 is in tests/integration/m02."""

import shutil

import pytest

from factory.core.errors import PathViolation, SandboxError, SandboxUnavailable
from factory.core.interfaces import SandboxClient
from factory.sandbox.broker import DockerBroker
from factory.sandbox.local import LocalSandbox
from factory.sandbox.runners.subprocess_runner import SubprocessRunner

from .conftest import CONFIG_DIR, copy_project, make_profile

ALL = ["compile", "import", "lint", "acceptance"]


@pytest.fixture
def no_docker_sandbox(tmp_path):
    """Docker switched off: forces the subprocess fallback."""
    return LocalSandbox(config_dir=CONFIG_DIR, use_docker=False, out_root=tmp_path / "out")


def test_ac_m02_08_unreachable_docker_falls_back(tmp_path, fixtures_dir):
    sandbox = LocalSandbox(config_dir=CONFIG_DIR,
                           broker=DockerBroker(base_url="tcp://127.0.0.1:1", timeout_s=2),
                           out_root=tmp_path / "out")
    ws = copy_project(fixtures_dir, "python_pass", tmp_path)
    report = sandbox.run_checks(ws, make_profile("python"), ["acceptance"])
    assert report.isolation == "subprocess" and report.passed == 3


def test_local_sandbox_is_a_sandbox_client(no_docker_sandbox):
    assert isinstance(no_docker_sandbox, SandboxClient)


def test_ac_m02_08_python_pass_with_subprocess(no_docker_sandbox, fixtures_dir, tmp_path):
    ws = copy_project(fixtures_dir, "python_pass", tmp_path)
    report = no_docker_sandbox.run_checks(ws, make_profile("python"), ALL,
                                          criteria_ids=["AC-1", "AC-2", "AC-3"])
    assert report.isolation == "subprocess"
    assert (report.passed, report.failed, report.errors) == (3, 0, 0)
    assert report.level_reached == "acceptance"
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "pass", "AC-3": "untested"}
    assert report.install_network is None      # no host install in the fallback


def test_ac_m02_08_python_fail_with_subprocess(no_docker_sandbox, fixtures_dir, tmp_path):
    ws = copy_project(fixtures_dir, "python_fail", tmp_path)
    report = no_docker_sandbox.run_checks(ws, make_profile("python"), ALL)
    assert report.isolation == "subprocess"
    assert (report.passed, report.failed, report.errors) == (2, 1, 0)
    [failure] = report.failures
    assert failure.test_id == "tests.test_leave::test_ac_2_overlapping_leaves_are_detected"
    assert failure.file == "tests/test_leave.py"
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "fail"}


def test_ac_m02_08_test_ids_filter(no_docker_sandbox, fixtures_dir, tmp_path):
    ws = copy_project(fixtures_dir, "python_fail", tmp_path)
    report = no_docker_sandbox.run_checks(
        ws, make_profile("python"), ["acceptance"],
        test_ids=["tests/test_leave.py::test_ac_1_days_requested_counts_both_ends"])
    assert (report.passed, report.failed) == (1, 0)


def test_ac_m02_08_compile_failure_with_subprocess(no_docker_sandbox, fixtures_dir, tmp_path):
    ws = copy_project(fixtures_dir, "python_pass", tmp_path)
    (ws / "app" / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
    report = no_docker_sandbox.run_checks(ws, make_profile("python"), ALL)
    assert report.level_reached == "compile" and report.errors == 1
    assert report.failures[0].file == "app/broken.py"


@pytest.mark.skipif(not SubprocessRunner().available(["node", "npm"]),
                    reason="Node.js is not installed on this host")
@pytest.mark.parametrize(("name", "counts"), [("node_pass", (3, 0)), ("node_fail", (2, 1))])
def test_ac_m02_08_node_with_subprocess(no_docker_sandbox, fixtures_dir, tmp_path, name,
                                        counts):
    ws = copy_project(fixtures_dir, name, tmp_path)
    report = no_docker_sandbox.run_checks(ws, make_profile("node"), ["compile", "acceptance"])
    assert report.isolation == "subprocess"
    assert (report.passed, report.failed) == counts


def test_ac_m02_08_no_toolchain_and_no_docker_is_unavailable(tmp_path, fixtures_dir):
    sandbox = LocalSandbox(config_dir=CONFIG_DIR, use_docker=False,
                           subprocess_runner=SubprocessRunner(tool_paths={}),
                           out_root=tmp_path / "out")
    ws = copy_project(fixtures_dir, "node_pass", tmp_path)
    if sandbox.subprocess_runner.available(["node", "npm"]):
        pytest.skip("Node.js is installed on this host")
    with pytest.raises(SandboxUnavailable):
        sandbox.run_checks(ws, make_profile("node"), ["acceptance"])


def test_profile_command_strings_are_never_run(no_docker_sandbox, fixtures_dir, tmp_path):
    ws = copy_project(fixtures_dir, "python_pass", tmp_path)
    evil = make_profile("python", test_command="echo PWNED > pwned.txt",
                        install_command="echo PWNED > pwned.txt")
    no_docker_sandbox.run_checks(ws, evil, ["acceptance"])
    assert not (ws / "pwned.txt").exists()


def test_analysis_only_language_is_rejected(no_docker_sandbox, tmp_path):
    with pytest.raises(SandboxError, match="analysis-only"):
        no_docker_sandbox.run_checks(tmp_path, make_profile("java"), ["acceptance"])


def test_workspace_must_be_under_root(tmp_path, fixtures_dir):
    sandbox = LocalSandbox(config_dir=CONFIG_DIR, workspaces_root=tmp_path / "workspaces",
                           use_docker=False, out_root=tmp_path / "out")
    ws = copy_project(fixtures_dir, "python_pass", tmp_path)
    with pytest.raises(PathViolation):
        sandbox.run_checks(ws, make_profile("python"), ["acceptance"])


def test_out_dirs_are_cleaned(no_docker_sandbox, fixtures_dir, tmp_path):
    ws = copy_project(fixtures_dir, "python_pass", tmp_path)
    no_docker_sandbox.run_checks(ws, make_profile("python"), ["acceptance"])
    assert list((tmp_path / "out").iterdir()) == []
    shutil.rmtree(ws)
