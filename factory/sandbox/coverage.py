"""Acceptance-criteria coverage: a test covers `AC-n` when its id or name contains
`AC-n`, `ac_n` or `AC_n` (case-insensitive)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal

from factory.sandbox.junit import CaseResult
from factory.schemas.reports import TestReport

Coverage = Literal["pass", "fail", "untested"]

_CRITERION = re.compile(r"(?<![A-Za-z0-9])ac[-_](\d+)(?!\d)", re.IGNORECASE)


def criteria_in(test_id: str) -> set[str]:
    return {f"AC-{int(n)}" for n in _CRITERION.findall(test_id)}


def _normalise(criterion: str) -> str:
    found = criteria_in(criterion)
    return next(iter(found)) if len(found) == 1 else criterion


def criteria_coverage(cases: Iterable[CaseResult],
                      criteria_ids: Iterable[str] | None = None) -> dict[str, Coverage]:
    """Each criterion is `fail` if any covering test failed or errored, `pass` if every
    covering test that ran passed, and `untested` if none ran (skipped tests don't count)."""
    result: dict[str, Coverage] = {_normalise(c): "untested" for c in criteria_ids or []}
    for case in cases:
        for criterion in criteria_in(case.test_id):
            current = result.get(criterion, "untested")
            if case.status in ("fail", "error"):
                result[criterion] = "fail"
            elif case.status == "pass" and current != "fail":
                result[criterion] = "pass"
            else:
                result.setdefault(criterion, "untested")
    return result


def apply_criteria(report: TestReport, criteria_ids: Iterable[str]) -> TestReport:
    """A copy of `report` where every listed criterion appears (missing ones `untested`)."""
    coverage = dict(report.criteria_coverage)
    for criterion in criteria_ids:
        coverage.setdefault(_normalise(criterion), "untested")
    return report.model_copy(update={"criteria_coverage": coverage})
