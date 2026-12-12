"""`BrokerClient`: the `SandboxClient` used by the worker, over HTTP to the broker."""

from __future__ import annotations

from pathlib import Path

import httpx

from factory.core.errors import (
    ConfigError,
    PathViolation,
    SandboxError,
    SandboxUnavailable,
    SandboxViolation,
)
from factory.core.interfaces import PreviewHandle
from factory.schemas.common import ValidationLevel
from factory.schemas.project import ProjectProfile
from factory.schemas.reports import TestReport
from factory.schemas.specs import Endpoint

_ERRORS: dict[str, type[Exception]] = {
    "violation": SandboxViolation, "unavailable": SandboxUnavailable, "path": PathViolation,
    "profile": ConfigError, "sandbox": SandboxError}


class BrokerClient:
    def __init__(self, base_url: str, workspaces_root: Path, *,
                 http: httpx.Client | None = None, timeout_s: float = 3600) -> None:
        self.workspaces_root = Path(workspaces_root).resolve()
        self.http = http or httpx.Client(
            base_url=base_url, trust_env=False,
            timeout=httpx.Timeout(timeout_s, connect=10.0))

    def _workspace(self, workspace: Path) -> str:
        try:
            return Path(workspace).resolve().relative_to(self.workspaces_root).as_posix()
        except ValueError as exc:
            raise PathViolation("workspace is outside the workspaces root") from exc

    def _send(self, method: str, url: str, json: dict | None = None) -> httpx.Response:
        try:
            response = self.http.request(method, url, json=json)
        except httpx.HTTPError as exc:
            raise SandboxUnavailable(f"sandbox broker unreachable: {exc}") from exc
        if response.status_code == 422:
            raise SandboxError(f"broker rejected the request: {response.text[:500]}")
        if response.status_code >= 400:
            try:
                data = response.json()
            except ValueError:
                data = {}
            error = _ERRORS.get(data.get("error"), SandboxError)
            raise error(data.get("detail") or f"broker error {response.status_code}")
        return response

    def run_checks(self, workspace: Path, profile: ProjectProfile,
                   levels: list[ValidationLevel], test_ids: list[str] | None = None, *,
                   criteria_ids: list[str] | None = None, run_id: str | None = None,
                   ticket_key: str | None = None) -> TestReport:
        body = {"workspace": self._workspace(workspace), "language": profile.language.value,
                "project_id": profile.project_id, "levels": [str(v) for v in levels],
                "test_ids": test_ids, "criteria_ids": criteria_ids, "run_id": run_id,
                "ticket_key": ticket_key}
        return TestReport.model_validate(self._send("POST", "/checks", body).json())

    def start_preview(self, workspace: Path, profile: ProjectProfile,
                      run_id: str) -> PreviewHandle:
        body = {"workspace": self._workspace(workspace), "language": profile.language.value,
                "project_id": profile.project_id, "run_id": run_id}
        return PreviewHandle.model_validate(self._send("POST", "/previews", body).json())

    def stop_preview(self, preview_id: str) -> None:
        self._send("DELETE", f"/previews/{preview_id}")

    def run_smoke(self, handle: PreviewHandle, endpoints: list[Endpoint]) -> TestReport:
        body = {"handle": handle.model_dump(mode="json"),
                "endpoints": [e.model_dump(mode="json") for e in endpoints]}
        return TestReport.model_validate(self._send("POST", "/smoke", body).json())

    def reap(self) -> dict:
        """One reaper pass in the broker (it holds the Docker socket and the run states)."""
        return self._send("POST", "/reap").json()

    def health(self) -> dict:
        return self._send("GET", "/health").json()

    def close(self) -> None:
        self.http.close()
