"""Sensitive-data findings. A secret's value is never stored: only kind, location,
fingerprint and placeholder."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import field_validator

from factory.schemas.common import StrictModel

FINGERPRINT_RE = re.compile(r"^[0-9a-f]{12}$")
PLACEHOLDER_RE = re.compile(r"^\[REDACTED:[a-z_]+_[0-9]+\]$")


class SecretKind(StrEnum):
    api_key = "api_key"
    private_key = "private_key"
    jwt = "jwt"
    bearer_token = "bearer_token"
    connection_string = "connection_string"
    password = "password"
    high_entropy = "high_entropy"
    email = "email"
    phone = "phone"
    custom = "custom"


class SecretFinding(StrictModel):
    kind: SecretKind
    location: str  # request, file, database, prompt (log for the logging filter)
    path: str | None = None
    line: int | None = None
    fingerprint: str
    placeholder: str

    @field_validator("fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not FINGERPRINT_RE.match(value):
            raise ValueError("fingerprint must be 12 lowercase hex characters")
        return value

    @field_validator("placeholder")
    @classmethod
    def _placeholder(cls, value: str) -> str:
        if not PLACEHOLDER_RE.match(value):
            raise ValueError("placeholder must look like [REDACTED:api_key_1]")
        return value


class RedactionResult(StrictModel):
    text: str
    findings: list[SecretFinding]


class RedactionSummary(StrictModel):
    counts: dict[str, int]
    findings: list[SecretFinding]

    @classmethod
    def of(cls, findings: list[SecretFinding]) -> RedactionSummary:
        counts: dict[str, int] = {}
        for finding in findings:
            counts[finding.kind.value] = counts.get(finding.kind.value, 0) + 1
        return cls(counts=counts, findings=findings)
