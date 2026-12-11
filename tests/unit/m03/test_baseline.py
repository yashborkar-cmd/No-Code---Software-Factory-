"""T03-12: baseline tests through the SandboxClient (AC-M03-10, first half)."""

from __future__ import annotations

from factory.core.errors import SandboxUnavailable, SandboxViolation
from factory.core.interfaces import SandboxClient
from factory.onboarding.baseline import run_baseline, to_baseline
from factory.schemas import utcnow
from factory.schemas.project import ProjectProfile

from .fakes import FakeSandbox, failure, report


def _profile(mode="full"):
    return ProjectProfile(
        project_id="p1", fingerprint="fp", language="python", framework=None,
        package_manager="pip", install_command=None, build_command=None,
        test_command="python -m pytest", start_command=None, entry_points=[], file_count=3,
        outline="", symbol_index_path="", database=None, baseline=None, mode=mode,
        created_at=utcnow())


def test_fake_is_a_sandbox_client():
    assert isinstance(FakeSandbox(), SandboxClient)


def test_ac_m03_10_baseline_runs_contract_and_acceptance(tmp_path):
    sandbox = FakeSandbox(report("tests.test_a::test_one", "tests.test_b::test_two"))
    result = run_baseline(tmp_path, _profile(), sandbox)
    assert sandbox.calls == [(tmp_path, "p1", ["contract", "acceptance"])]
    assert result.failed == ["tests.test_a::test_one", "tests.test_b::test_two"]
    assert result.errored == [] and result.duration_s == 1.5


def test_baseline_passed_comes_from_passed_ids():
    """M03 contract request: `passed` is filled from `TestReport.passed_ids`, sorted."""
    result = to_baseline(report("tests.test_a::test_one",
                                passing=("tests.test_b::test_z", "tests.test_a::test_ok")))
    assert result.passed == ["tests.test_a::test_ok", "tests.test_b::test_z"]
    assert result.failed == ["tests.test_a::test_one"]


def test_baseline_passed_empty_when_runner_gave_no_ids():
    assert to_baseline(report("tests.test_a::test_one")).passed == []


def test_step_failures_are_errored():
    base = report()
    base.failures.append(failure("acceptance"))
    assert to_baseline(base).errored == ["acceptance"]


def test_no_baseline_unless_full_mode(tmp_path):
    sandbox = FakeSandbox()
    assert run_baseline(tmp_path, _profile("unverified"), sandbox) is None
    assert run_baseline(tmp_path, _profile("analysis_only"), sandbox) is None
    assert sandbox.calls == []


def test_sandbox_failure_gives_no_baseline(tmp_path):
    for error in (SandboxUnavailable("no docker"), SandboxViolation("killed")):
        assert run_baseline(tmp_path, _profile(), FakeSandbox(error)) is None
