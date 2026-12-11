"""Human alerts (only 4, 7 and 10)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime

from factory.schemas.common import Severity, StrictModel


class AlertKind(StrEnum):
    provider_failure = "provider_failure"  # alert 4
    high_impact_ambiguity = "high_impact_ambiguity"  # alert 7
    low_pass_rate = "low_pass_rate"  # alert 10


class Alert(StrictModel):
    id: str
    run_id: str
    ticket_key: str | None
    kind: AlertKind
    severity: Severity
    question: str
    evidence: str
    options: list[str]
    default_option: str
    deadline: AwareDatetime
    status: Literal["open", "answered", "defaulted"]
    answer: str | None
