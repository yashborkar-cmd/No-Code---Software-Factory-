"""T02-17 and T02-18: Java (Maven) and C# sample projects pass and fail correctly in Docker
with their flags on (AC-M02-02). The failing sample's sources are written over the installed
passing workspace (like a fix iteration), so the slow dependency install runs once; copying
the installed `.factory` folder would hit the Windows path-length limit."""

import shutil

import pytest

from factory.core.policy import Features, load_policy
from factory.sandbox.local import LocalSandbox

from .conftest import CONFIG_DIR, copy_project, make_profile

pytestmark = pytest.mark.docker


@pytest.fixture(scope="module")
def sandbox(broker, tmp_path_factory):
    policy = load_policy(CONFIG_DIR / "policy.yaml")
    policy = policy.model_copy(update={"features": Features(java_profile=True,
                                                            csharp_profile=True)})
    return LocalSandbox(policy=policy, config_dir=CONFIG_DIR, broker=broker,
                        out_root=tmp_path_factory.mktemp("out"))


@pytest.mark.parametrize("language", ["java", "csharp"])
def test_ac_m02_02_flagged_language_pass_and_fail(sandbox, fixtures_dir, tmp_path, language):
    profile = make_profile(language, project_id="m02test")
    good = copy_project(fixtures_dir, f"{language}_pass", tmp_path)
    report = sandbox.run_checks(good, profile, ["compile", "acceptance"],
                                criteria_ids=["AC-1", "AC-2"])
    assert report.isolation == "docker" and report.install_network == "open"
    assert (report.passed, report.failed, report.errors) == (3, 0, 0), report.failures
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "pass"}

    bad = good
    # shutil.copy (not copy2): the edited sources get a fresh mtime, as an agent's writes do,
    # so Maven and MSBuild see them as newer than the earlier build.
    shutil.copytree(fixtures_dir / "projects" / f"{language}_fail", bad, dirs_exist_ok=True,
                    copy_function=shutil.copy)
    report = sandbox.run_checks(bad, profile, ["compile", "acceptance"],
                                criteria_ids=["AC-1", "AC-2"])
    assert report.install_network == "open"          # cached install, recorded network
    assert (report.passed, report.failed, report.errors) == (2, 1, 0), report.failures
    [failure] = report.failures
    assert "AC_2" in failure.test_id and failure.line
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "fail"}

    # The report's own id goes back in, as the fix loop does; the profile maps it.
    only = sandbox.run_checks(bad, profile, ["acceptance"], test_ids=[failure.test_id])
    assert (only.passed, only.failed) == (0, 1)      # test-id filter and stale reports
