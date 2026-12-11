"""A fake SandboxClient for M03 unit tests: records calls, returns a canned report."""

from __future__ import annotations

from pathlib import Path

from factory.schemas.reports import TestFailure, TestReport


def failure(test_id: str) -> TestFailure:
    return TestFailure(test_id=test_id, file=None, line=None, message="boom", trace_tail="",
                       fingerprint="f" * 40)


def report(*failing: str, passed: int = 3, passing: tuple[str, ...] = ()) -> TestReport:
    """A report with the given failing ids and, optionally, the passing ids (`passed_ids`)."""
    return TestReport(passed=len(passing) or passed, failed=len(failing), errors=0, skipped=0,
                      duration_s=1.5, failures=[failure(t) for t in failing],
                      level_reached="acceptance", criteria_coverage={}, isolation="docker",
                      passed_ids=list(passing))


class FakeSandbox:
    def __init__(self, result: TestReport | Exception | None = None) -> None:
        self.result = result if result is not None else report()
        self.calls: list[tuple[Path, str, list[str]]] = []

    def run_checks(self, workspace, profile, levels, test_ids=None):
        self.calls.append((Path(workspace), profile.project_id, [str(lv) for lv in levels]))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def start_preview(self, workspace, profile, run_id):  # pragma: no cover - unused
        raise NotImplementedError

    def stop_preview(self, preview_id):  # pragma: no cover - unused
        raise NotImplementedError

    def run_smoke(self, handle, endpoints):  # pragma: no cover - unused
        raise NotImplementedError
