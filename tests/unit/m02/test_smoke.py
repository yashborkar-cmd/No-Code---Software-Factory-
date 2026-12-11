"""T02-14: HTTP smoke runner from endpoints (AC-M02-11), against an in-memory app."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from factory.core.errors import SandboxError
from factory.core.interfaces import PreviewHandle
from factory.sandbox.smoke import run_smoke, sample, shape_errors
from factory.schemas.specs import Endpoint

LEAVE_IN = {"type": "object", "required": ["employee", "days"],
            "properties": {"employee": {"type": "string"}, "days": {"type": "integer"}}}
LEAVE_OUT = {"type": "object", "required": ["id", "employee", "days"],
             "properties": {"id": {"type": "integer"}, "employee": {"type": "string"},
                            "days": {"type": "integer"}}}


def _handle(url="http://127.0.0.1:8123"):
    return PreviewHandle(id="pv-1", url=url, container_id=None,
                         expires_at=datetime.now(UTC) + timedelta(hours=1))


def _app(broken_get=False):
    leaves = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/leaves":
            data = json.loads(request.content)
            leave = {"id": len(leaves) + 7, **data}
            leaves[leave["id"]] = leave
            return httpx.Response(201, json=leave)
        if request.method == "GET" and request.url.path.startswith("/leaves/"):
            leave_id = int(request.url.path.rsplit("/", 1)[1])
            if broken_get:
                return httpx.Response(200, json={"id": "wrong"})
            return httpx.Response(200, json=leaves[leave_id]) if leave_id in leaves else \
                httpx.Response(404, json={})
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


ENDPOINTS = [
    Endpoint(method="GET", path="/leaves/{leave_id}", request_schema=None,
             response_schema=LEAVE_OUT, status_codes=[200, 404], criteria_ids=["AC-2"]),
    Endpoint(method="POST", path="/leaves", request_schema=LEAVE_IN, response_schema=LEAVE_OUT,
             status_codes=[201, 422], criteria_ids=["AC-1"]),
    Endpoint(method="GET", path="/health", request_schema=None, response_schema=None,
             status_codes=[200], criteria_ids=[]),
]


def test_ac_m02_11_smoke_passes_and_maps_criteria():
    report = run_smoke(_handle(), ENDPOINTS, client=_app())
    assert (report.passed, report.failed) == (3, 0), report.failures
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "pass"}
    assert report.level_reached == "contract"


def test_ac_m02_11_smoke_detects_bad_shape():
    report = run_smoke(_handle(), ENDPOINTS, client=_app(broken_get=True))
    assert (report.passed, report.failed) == (2, 1)
    [failure] = report.failures
    assert failure.test_id == "GET /leaves/{leave_id}"
    assert "body.id: expected integer" in failure.message
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "fail"}


def test_ac_m02_11_smoke_detects_wrong_status():
    endpoint = Endpoint(method="GET", path="/missing", request_schema=None,
                        response_schema=None, status_codes=[200], criteria_ids=["AC-3"])
    report = run_smoke(_handle(), [endpoint], client=_app())
    assert report.failed == 1 and "status 404" in report.failures[0].message
    assert report.criteria_coverage == {"AC-3": "fail"}


def test_ac_m02_11_smoke_refuses_non_local_urls():
    with pytest.raises(SandboxError):
        run_smoke(_handle("http://example.com"), ENDPOINTS, client=_app())
    with pytest.raises(SandboxError):
        run_smoke(_handle("https://127.0.0.1:1"), ENDPOINTS, client=_app())


def test_sample_values():
    assert sample(LEAVE_IN) == {"employee": "sample", "days": 1}
    assert sample({"type": "array", "items": {"type": "string", "format": "date"}}) == \
        ["2026-01-05"]
    assert sample({"anyOf": [{"type": "boolean"}, {"type": "null"}]}) is True
    assert sample({"type": "string", "enum": ["annual", "sick"]}) == "annual"


def test_shape_errors():
    assert shape_errors({"id": 1, "employee": "a", "days": 2}, LEAVE_OUT) == []
    assert shape_errors({"id": 1}, LEAVE_OUT) == ["body: missing key 'employee'",
                                                 "body: missing key 'days'"]
    assert shape_errors([{"id": "x"}], {"type": "array", "items": LEAVE_OUT})[0].startswith(
        "body[0].id")
