"""HTTP smoke tests against a running preview, generated from the architecture's endpoints.

Language-independent: each endpoint is called with sample data built from its request
schema, and its status code and response shape are checked. Criteria coverage comes from
each endpoint's `criteria_ids`. Only previews on localhost are ever called.
"""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from factory.core.errors import SandboxError
from factory.core.interfaces import PreviewHandle
from factory.core.redaction import redact
from factory.sandbox.coverage import Coverage
from factory.sandbox.fingerprint import fingerprint
from factory.schemas.reports import TestFailure, TestReport
from factory.schemas.specs import Endpoint

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_METHOD_ORDER = {"POST": 0, "PUT": 1, "PATCH": 2, "GET": 3, "HEAD": 3, "OPTIONS": 3,
                 "DELETE": 4}
_PARAM = re.compile(r"\{(\w+)\}|:(\w+)")
_FORMATS = {"date": "2026-01-05", "date-time": "2026-01-05T09:00:00Z",
            "email": "user@example.com", "uri": "http://example.com", "uuid":
            "00000000-0000-4000-8000-000000000001"}


def sample(schema: dict | None, depth: int = 0) -> Any:
    """Sample value for a (small subset of) JSON schema."""
    if not schema or depth > 6:
        return None
    if "example" in schema:
        return schema["example"]
    if "default" in schema:
        return schema["default"]
    if schema.get("enum"):
        return schema["enum"][0]
    for key in ("anyOf", "oneOf", "allOf"):
        if schema.get(key):
            return sample(schema[key][0], depth + 1)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), None)
    if kind == "object" or "properties" in schema:
        return {name: sample(sub, depth + 1)
                for name, sub in (schema.get("properties") or {}).items()}
    if kind == "array":
        return [sample(schema.get("items") or {"type": "string"}, depth + 1)]
    if kind == "integer":
        return max(int(schema.get("minimum", 1)), 1)
    if kind == "number":
        return float(max(schema.get("minimum", 1), 1))
    if kind == "boolean":
        return True
    if kind == "string":
        return _FORMATS.get(schema.get("format", ""), "sample")
    return None


def shape_errors(value: Any, schema: dict | None, where: str = "body") -> list[str]:
    """Loose shape check: types, required keys, first array item."""
    if not schema:
        return []
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind] if kind else []
    if value is None:
        return [] if "null" in kinds or not kinds else [f"{where}: null"]
    checks = {"object": dict, "array": list, "string": str, "boolean": bool,
              "integer": int, "number": (int, float)}
    if kinds and not any(isinstance(value, checks.get(k, object)) for k in kinds
                         if k != "null"):
        return [f"{where}: expected {'/'.join(kinds)}, got {type(value).__name__}"]
    errors: list[str] = []
    if isinstance(value, dict):
        for key, sub in (schema.get("properties") or {}).items():
            if key in value:
                errors += shape_errors(value[key], sub, f"{where}.{key}")
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{where}: missing key {key!r}")
    if isinstance(value, list) and value and schema.get("items"):
        errors += shape_errors(value[0], schema["items"], f"{where}[0]")
    return errors


def _check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in LOCAL_HOSTS:
        raise SandboxError("smoke tests only call previews on localhost")
    return url.rstrip("/")


def connect_base(base: str) -> str:
    """Inside the compose broker container, `127.0.0.1` is the container itself, not the
    Docker host where the preview port is published. `FACTORY_PREVIEW_CONNECT_HOST` (for
    example `host.docker.internal`) names where to connect instead. The handle's URL was
    already checked to be localhost, so previews stay the only possible target."""
    import os

    host = os.environ.get("FACTORY_PREVIEW_CONNECT_HOST", "").strip()
    if not host:
        return base
    parts = urlsplit(base)
    return parts._replace(netloc=f"{host}:{parts.port}" if parts.port else host).geturl()


def _fill_path(path: str, ids: dict[str, Any]) -> str:
    def value(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        return str(ids.get(name, ids.get("id", 1)))
    return _PARAM.sub(value, path)


def _failure(test_id: str, message: str, detail: str) -> TestFailure:
    return TestFailure(test_id=test_id, file=None, line=None,
                       message=redact(message, "file").text,
                       trace_tail=redact("\n".join(detail.splitlines()[-30:]), "file").text,
                       fingerprint=fingerprint(test_id, message))


def run_smoke(handle: PreviewHandle, endpoints: list[Endpoint], *,
              client: httpx.Client | None = None, timeout_s: float = 10) -> TestReport:
    base = connect_base(_check_url(handle.url))
    own = client is None
    http = client or httpx.Client(timeout=timeout_s, follow_redirects=False, trust_env=False)
    started = time.monotonic()
    passed = 0
    failures: list[TestFailure] = []
    coverage: dict[str, Coverage] = {}
    ids: dict[str, Any] = {}
    ordered = sorted(endpoints, key=lambda e: _METHOD_ORDER.get(e.method.upper(), 3))
    try:
        for endpoint in ordered:
            method = endpoint.method.upper()
            test_id = f"{method} {endpoint.path}"
            expected = [c for c in endpoint.status_codes if 200 <= c < 300] or list(
                range(200, 300))
            problems: list[str] = []
            detail = ""
            try:
                body = sample(endpoint.request_schema) if method in {"POST", "PUT",
                                                                     "PATCH"} else None
                response = http.request(method, base + _fill_path(endpoint.path, ids),
                                        json=body)
                detail = response.text[:2000]
                if response.status_code not in expected:
                    problems.append(f"status {response.status_code}, expected "
                                    f"{'/'.join(map(str, expected[:5]))}")
                elif endpoint.response_schema:
                    try:
                        payload = response.json()
                    except ValueError:
                        problems.append("response is not JSON")
                    else:
                        problems += shape_errors(payload, endpoint.response_schema)
                        if isinstance(payload, dict) and "id" in payload and method == "POST":
                            ids["id"] = payload["id"]
            except httpx.HTTPError as exc:
                problems.append(f"request failed: {type(exc).__name__}")
            ok = not problems
            if ok:
                passed += 1
            else:
                failures.append(_failure(test_id, f"{test_id}: {problems[0]}", detail))
            for criterion in endpoint.criteria_ids:
                if not ok:
                    coverage[criterion] = "fail"
                else:
                    coverage.setdefault(criterion, "pass")
    finally:
        if own:
            http.close()
    return TestReport(passed=passed, failed=len(failures), errors=0, skipped=0,
                      duration_s=round(time.monotonic() - started, 3), failures=failures,
                      level_reached="contract", criteria_coverage=coverage,
                      isolation="docker")
