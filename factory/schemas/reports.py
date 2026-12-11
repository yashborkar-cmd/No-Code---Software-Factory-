"""Test and review reports."""

from __future__ import annotations

from typing import Literal

from factory.schemas.common import StrictModel, ValidationLevel


class TestFailure(StrictModel):
    __test__ = False  # not a pytest test class

    test_id: str
    file: str | None
    line: int | None
    message: str
    trace_tail: str
    fingerprint: str


class TestReport(StrictModel):
    __test__ = False  # not a pytest test class

    passed: int
    failed: int
    errors: int
    skipped: int
    duration_s: float
    failures: list[TestFailure]
    level_reached: ValidationLevel
    criteria_coverage: dict[str, Literal["pass", "fail", "untested"]]
    isolation: Literal["docker", "subprocess"]
    # Network the dependency install step had: "proxy" (allowlist), "open" (no proxy;
    # install scripts disabled), "none"; None when no install ran (M02 contract request).
    install_network: Literal["none", "proxy", "open"] | None = None
    # Ids of the passing test cases (M03 contract request); empty when the runner did not
    # report them, so old reports still validate.
    passed_ids: list[str] = []


class ReviewIssue(StrictModel):
    severity: Literal["blocking", "major", "minor"]
    category: str
    file: str
    line: int | None
    message: str
    source: Literal["static", "llm"]


class ReviewReport(StrictModel):
    issues: list[ReviewIssue]
