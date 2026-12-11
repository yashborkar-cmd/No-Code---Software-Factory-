"""T02-16: broker service and BrokerClient; request validation (AC-M02-12)."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from factory.core.errors import PathViolation, SandboxError, SandboxViolation
from factory.core.interfaces import PreviewHandle, SandboxClient
from factory.sandbox.local import LocalSandbox
from factory.sandbox.service.app import create_app
from factory.sandbox.service.client import BrokerClient
from factory.schemas.reports import TestReport

from .conftest import CONFIG_DIR, copy_project, make_profile

REPORT = TestReport(passed=1, failed=0, errors=0, skipped=0, duration_s=0.1, failures=[],
                    level_reached="acceptance", criteria_coverage={}, isolation="docker")
HANDLE = PreviewHandle(id="pv-abc", url="http://127.0.0.1:9", container_id="c1",
                       expires_at=datetime.now(UTC) + timedelta(hours=1))


class FakeSandbox:
    def __init__(self, registry, error=None):
        self.registry = registry
        self.error = error
        self.calls = []

    def docker_available(self):
        return False

    def _go(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if self.error:
            raise self.error

    def run_checks(self, workspace, profile, levels, test_ids=None, **kwargs):
        self._go("run_checks", workspace, profile, levels, test_ids, **kwargs)
        return REPORT

    def start_preview(self, workspace, profile, run_id):
        self._go("start_preview", workspace, profile, run_id)
        return HANDLE

    def stop_preview(self, preview_id):
        self._go("stop_preview", preview_id)

    def run_smoke(self, handle, endpoints):
        self._go("run_smoke", handle, endpoints)
        return REPORT


@pytest.fixture
def root(tmp_path):
    (tmp_path / "workspaces" / "p1" / "main").mkdir(parents=True)
    return tmp_path / "workspaces"


@pytest.fixture
def fake(registry):
    return FakeSandbox(registry)


@pytest.fixture
def http(fake, root):
    return TestClient(create_app(fake, root))


PREVIEW = {"workspace": "p1/main", "language": "python", "project_id": "p1", "run_id": "r1"}


def _checks(**overrides):
    body = {"workspace": "p1/main", "language": "python", "project_id": "p1",
            "levels": ["acceptance"]}
    body.update(overrides)
    return body


def test_ac_m02_12_valid_checks_request(http, fake, root):
    response = http.post("/checks", json=_checks(test_ids=["tests/test_a.py::test_x[1]"]))
    assert response.status_code == 200, response.text
    assert TestReport.model_validate(response.json()) == REPORT
    _name, (workspace, profile, _levels, test_ids), _ = fake.calls[0]
    assert workspace == (root / "p1" / "main").resolve()
    assert profile.language == "python" and profile.test_command is None
    assert test_ids == ["tests/test_a.py::test_x[1]"]


@pytest.mark.parametrize("language", ["cobol", "java", "csharp", "../python"])
def test_ac_m02_12_rejects_unknown_or_disabled_profiles(http, fake, language):
    response = http.post("/checks", json=_checks(language=language))
    assert response.status_code in (400, 422)
    assert fake.calls == []


@pytest.mark.parametrize("workspace", ["../outside", "p1/../../x", "/etc", "C:\\Windows",
                                       "p1/missing"])
def test_ac_m02_12_rejects_paths_outside_the_root(http, fake, workspace):
    response = http.post("/checks", json=_checks(workspace=workspace))
    assert response.status_code == 400 and response.json()["error"] == "path"
    assert fake.calls == []


def test_ac_m02_12_absolute_path_inside_root_is_accepted(http, fake, root):
    response = http.post("/checks", json=_checks(workspace=str(root / "p1" / "main")))
    assert response.status_code == 200


@pytest.mark.parametrize("field", ["command", "test_command", "install_command", "cmd",
                                   "script", "shell", "entrypoint"])
def test_ac_m02_12_rejects_any_command_string(http, fake, field):
    response = http.post("/checks", json=_checks(**{field: "rm -rf /"}))
    assert response.status_code == 422
    assert fake.calls == []
    response = http.post("/previews", json={**PREVIEW, field: "x"})
    assert response.status_code == 422


@pytest.mark.parametrize("test_id", ["a; rm -rf /", "a && b", "$(id)", "`id`", "a\nb",
                                     "a | b", "a > f"])
def test_ac_m02_12_rejects_shell_characters_in_test_ids(http, fake, test_id):
    assert http.post("/checks", json=_checks(test_ids=[test_id])).status_code == 422
    assert fake.calls == []


def test_ac_m02_12_rejects_bad_ids(http, fake):
    assert http.post("/checks", json=_checks(project_id="../p")).status_code == 422
    assert http.post("/checks", json=_checks(run_id="r 1")).status_code == 422
    assert http.post("/checks", json=_checks(ticket_key="x")).status_code == 422
    assert http.delete("/previews/..%2Fx").status_code in (400, 404, 405)
    assert fake.calls == []


def test_previews_and_smoke_routes(http, fake):
    response = http.post("/previews", json=PREVIEW)
    assert response.status_code == 200
    assert PreviewHandle.model_validate(response.json()) == HANDLE
    assert http.delete("/previews/pv-abc").status_code == 204
    smoke = http.post("/smoke", json={"handle": HANDLE.model_dump(mode="json"),
                                      "endpoints": []})
    assert smoke.status_code == 200
    assert [c[0] for c in fake.calls] == ["start_preview", "stop_preview", "run_smoke"]


def test_health(http):
    data = http.get("/health").json()
    assert data["status"] == "ok" and data["languages"] == ["node", "python"]


def test_client_is_a_sandbox_client(root, http):
    assert isinstance(BrokerClient("http://testserver", root, http=http), SandboxClient)


@pytest.mark.parametrize(("error", "expected"), [
    (SandboxViolation("memory limit"), SandboxViolation),
    (SandboxError("boom"), SandboxError)])
def test_client_maps_errors_back(registry, root, error, expected):
    http = TestClient(create_app(FakeSandbox(registry, error=error), root))
    client = BrokerClient("http://testserver", root, http=http)
    with pytest.raises(expected, match=str(error)):
        client.run_checks(root / "p1" / "main", make_profile("python"), ["acceptance"])


def test_client_refuses_workspace_outside_root(root, http, tmp_path):
    client = BrokerClient("http://testserver", root, http=http)
    with pytest.raises(PathViolation):
        client.run_checks(tmp_path, make_profile("python"), ["acceptance"])


def test_client_end_to_end_with_local_sandbox(tmp_path, fixtures_dir):
    """Real LocalSandbox (subprocess fallback) behind the service, BrokerClient in front."""
    root = tmp_path / "workspaces"
    ws = copy_project(fixtures_dir, "python_fail", root / "p1")
    sandbox = LocalSandbox(config_dir=CONFIG_DIR, use_docker=False, workspaces_root=root,
                           out_root=tmp_path / "out")
    client = BrokerClient("http://testserver", root,
                          http=TestClient(create_app(sandbox, root)))
    report = client.run_checks(ws, make_profile("python"), ["acceptance"],
                               criteria_ids=["AC-1", "AC-2"], run_id="r1", ticket_key="LM-6")
    assert (report.passed, report.failed) == (2, 1)
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "fail"}
    assert report.isolation == "subprocess"
