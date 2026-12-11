"""Request bodies of the broker service. They carry ids and paths, never commands."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from factory.core.errors import PathViolation
from factory.core.interfaces import PreviewHandle
from factory.core.paths import check_id as _check_id
from factory.schemas.common import ValidationLevel
from factory.schemas.specs import Endpoint

_COMMANDISH = re.compile(r"command|cmd|script|shell|exec|entrypoint", re.IGNORECASE)
_TICKET = re.compile(r"^[A-Z]{2,5}-\d{1,9}$")
_UNSAFE_TEST_ID = re.compile(r"[;&|$`<>\x00-\x1f]")


def check_id(value: str, what: str) -> str:
    try:
        return _check_id(value, what)
    except PathViolation as exc:
        raise ValueError(str(exc)) from exc


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _no_commands(cls, data: Any) -> Any:
        if isinstance(data, dict):
            bad = sorted(k for k in data if isinstance(k, str) and _COMMANDISH.search(k))
            if bad:
                raise ValueError(f"command strings are not accepted (fields: {bad})")
        return data


class _Workload(_Request):
    workspace: str          # relative to the workspaces root (or absolute inside it)
    language: str           # a profile id from config/languages/
    project_id: str

    @field_validator("project_id")
    @classmethod
    def _project(cls, value: str) -> str:
        return check_id(value, "project id")

    @field_validator("language")
    @classmethod
    def _language(cls, value: str) -> str:
        return check_id(value, "language")


class ChecksRequest(_Workload):
    levels: list[ValidationLevel]
    test_ids: list[str] | None = None
    criteria_ids: list[str] | None = None
    run_id: str | None = None
    ticket_key: str | None = None

    @field_validator("test_ids")
    @classmethod
    def _test_ids(cls, values: list[str] | None) -> list[str] | None:
        for value in values or []:
            if not value or len(value) > 500 or _UNSAFE_TEST_ID.search(value):
                raise ValueError("test ids may not contain shell characters")
        return values

    @field_validator("run_id")
    @classmethod
    def _run(cls, value: str | None) -> str | None:
        return None if value is None else check_id(value, "run id")

    @field_validator("ticket_key")
    @classmethod
    def _ticket(cls, value: str | None) -> str | None:
        if value is not None and not _TICKET.match(value):
            raise ValueError("invalid ticket key")
        return value


class PreviewRequest(_Workload):
    run_id: str

    @field_validator("run_id")
    @classmethod
    def _run(cls, value: str) -> str:
        return check_id(value, "run id")


class SmokeRequest(_Request):
    handle: PreviewHandle
    endpoints: list[Endpoint]
