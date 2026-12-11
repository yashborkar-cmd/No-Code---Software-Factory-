"""Pass rate and delivery labels, computed from the final state (deterministic)."""

from __future__ import annotations

from typing import Any

from factory.schemas.reports import ReviewReport, TestReport
from factory.schemas.runs import DeliveryLabel

LABELS = {label.value for label in DeliveryLabel}


def pass_rate(report: TestReport | None) -> float | None:
    """Passed criteria / all criteria of the final report; None when there are none."""
    coverage = report.criteria_coverage if report else None
    if not coverage:
        return None
    return sum(1 for v in coverage.values() if v == "pass") / len(coverage)


def tests_ran(report: TestReport | None) -> bool:
    return report is not None and (report.passed + report.failed + report.errors) > 0


def compute_labels(state: dict[str, Any], *, report: TestReport | None,
                   review: ReviewReport | None, route: str | None, status: str | None,
                   outgoing_blocked: bool = False) -> list[DeliveryLabel]:
    """`partial`: a stop reason is set. `unsafe`: an unresolved blocking review issue, or a
    secret the factory introduced. `unverified`: no tests ran (nothing to verify in
    analysis-only runs). `needs_review` is set by M05 (alert 10) and kept as it comes."""
    labels = {lb for lb in (state.get("labels") or []) if lb in LABELS}
    if state.get("stop_reason") or status in ("partial", "failed"):
        labels.add("partial")
    if outgoing_blocked or (review and any(i.severity == "blocking" for i in review.issues)):
        labels.add("unsafe")
    if route != "analysis_only" and not tests_ran(report):
        labels.add("unverified")
    return [DeliveryLabel(lb) for lb in sorted(labels)]


__all__ = ["compute_labels", "pass_rate", "tests_ran"]
