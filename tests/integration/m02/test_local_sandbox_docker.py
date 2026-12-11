"""T02-12: sample projects pass and fail correctly in Docker (AC-M02-02)."""

import pytest

from factory.sandbox.local import LocalSandbox

from .conftest import CONFIG_DIR, copy_project, make_profile

pytestmark = pytest.mark.docker

CASES = [
    ("python", "python_pass", (3, 0, 0), {"AC-1": "pass", "AC-2": "pass"}),
    ("python", "python_fail", (2, 1, 0), {"AC-1": "pass", "AC-2": "fail"}),
    ("node", "node_pass", (3, 0, 0), {"AC-1": "pass", "AC-2": "pass"}),
    ("node", "node_fail", (2, 1, 0), {"AC-1": "pass", "AC-2": "fail"}),
]


@pytest.fixture
def sandbox(broker, tmp_path):
    return LocalSandbox(config_dir=CONFIG_DIR, broker=broker, out_root=tmp_path / "out")


@pytest.mark.parametrize(("language", "name", "counts", "coverage"), CASES)
def test_ac_m02_02_sample_projects_in_docker(sandbox, fixtures_dir, tmp_path, language, name,
                                             counts, coverage):
    ws = copy_project(fixtures_dir, name, tmp_path)
    report = sandbox.run_checks(ws, make_profile(language, project_id="m02test"),
                                ["compile", "import", "lint", "acceptance"],
                                criteria_ids=["AC-1", "AC-2"], run_id="r-m02")
    assert report.isolation == "docker"
    assert (report.passed, report.failed, report.errors) == counts, report.failures
    assert report.level_reached == "acceptance"
    assert report.criteria_coverage == coverage
    assert report.install_network == "open"
    if counts[1]:
        [failure] = report.failures
        assert "AC-2" in failure.test_id or "ac_2" in failure.test_id
        assert failure.fingerprint and failure.trace_tail
