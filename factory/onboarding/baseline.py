"""Baseline tests: run the project's own tests once on `base/` before any change.

A failing baseline is fine: it only defines what counts as a regression later. Runs only
in `full` mode, through the `SandboxClient` (never Docker directly).
"""

from __future__ import annotations

import logging
from pathlib import Path

from factory.core.errors import SandboxError
from factory.core.interfaces import SandboxClient
from factory.schemas.common import ValidationLevel
from factory.schemas.project import BaselineResult, ProjectMode, ProjectProfile
from factory.schemas.reports import TestReport

log = logging.getLogger(__name__)

LEVELS = [ValidationLevel.contract, ValidationLevel.acceptance]
# Failures whose id is a level name come from the step itself (the test command crashed
# or wrote no report), not from a test case.
_STEP_IDS = {level.value for level in ValidationLevel}


def to_baseline(report: TestReport) -> BaselineResult:
    """Passing, failed and errored test ids from a report. Passing ids come from
    `report.passed_ids` (empty when the runner did not report them)."""
    passed = sorted(set(report.passed_ids))
    failed = sorted({f.test_id for f in report.failures if f.test_id not in _STEP_IDS})
    errored = sorted({f.test_id for f in report.failures if f.test_id in _STEP_IDS})
    return BaselineResult(passed=passed, failed=failed, errored=errored,
                          duration_s=report.duration_s)


def run_baseline(base: Path, profile: ProjectProfile, sandbox: SandboxClient
                 ) -> BaselineResult | None:
    """Run the tests once (`contract` and `acceptance` levels). None when the project is
    not in `full` mode or the sandbox cannot run it (onboarding carries on)."""
    if profile.mode != ProjectMode.full:
        return None
    try:
        report = sandbox.run_checks(Path(base), profile, list(LEVELS))
    except SandboxError as exc:
        log.warning("baseline tests not run: %s", type(exc).__name__)
        return None
    result = to_baseline(report)
    log.info("baseline: passed=%d failed=%d errors=%d", report.passed, report.failed,
             report.errors)
    return result
