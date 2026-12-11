"""T02-14: smoke tests against a real preview through LocalSandbox (AC-M02-11)."""

import shutil

import pytest

from factory.sandbox.local import LocalSandbox
from factory.schemas.specs import Endpoint

from .conftest import CONFIG_DIR, make_profile

pytestmark = pytest.mark.docker

LEAVE_IN = {"type": "object", "required": ["employee", "days"],
            "properties": {"employee": {"type": "string"}, "days": {"type": "integer"}}}
LEAVE_OUT = {"type": "object", "required": ["id", "employee", "days"],
             "properties": {"id": {"type": "integer"}, "employee": {"type": "string"},
                            "days": {"type": "integer"}}}
ENDPOINTS = [
    Endpoint(method="POST", path="/leaves", request_schema=LEAVE_IN, response_schema=LEAVE_OUT,
             status_codes=[201, 422], criteria_ids=["AC-1"]),
    Endpoint(method="GET", path="/leaves/{leave_id}", request_schema=None,
             response_schema=LEAVE_OUT, status_codes=[200, 404], criteria_ids=["AC-2"]),
    Endpoint(method="GET", path="/leaves", request_schema=None,
             response_schema={"type": "array", "items": LEAVE_OUT}, status_codes=[200],
             criteria_ids=["AC-2"]),
    Endpoint(method="DELETE", path="/leaves/{leave_id}", request_schema=None,
             response_schema=None, status_codes=[204], criteria_ids=["AC-3"]),
]


@pytest.mark.parametrize(("name", "language"), [("fastapi_app", "python"),
                                                ("express_app", "node")])
def test_ac_m02_11_smoke_against_preview(broker, fixtures_dir, tmp_path, name, language):
    ws = tmp_path / name
    shutil.copytree(fixtures_dir / "previews" / name, ws)
    sandbox = LocalSandbox(config_dir=CONFIG_DIR, broker=broker, out_root=tmp_path / "out")
    handle = sandbox.start_preview(ws, make_profile(language, project_id="m02test"),
                                   "r-smoke")
    try:
        report = sandbox.run_smoke(handle, ENDPOINTS)
    finally:
        sandbox.stop_preview(handle.id)
    # The sample apps have no DELETE route: that endpoint must fail, the rest pass.
    assert (report.passed, report.failed) == (3, 1), report.failures
    assert report.failures[0].test_id == "DELETE /leaves/{leave_id}"
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "pass", "AC-3": "fail"}
    assert report.isolation == "docker" and report.level_reached == "contract"
    assert broker.list(labels={"factory.preview_id": handle.id}) == []
