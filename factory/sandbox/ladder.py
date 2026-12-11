"""Validation ladder: compile → import → lint → contract → acceptance.

Runs only the requested levels, in that order, and stops at the first failing one.
`level_reached` is the last level attempted. A level the profile cannot run (no command
for this project) is passed over without running anything.
"""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from factory.core.errors import SandboxError
from factory.core.policy import Timeouts
from factory.core.redaction import redact
from factory.sandbox import junit
from factory.sandbox.commands import CommandBuilder, TestCommand, image_for
from factory.sandbox.coverage import criteria_coverage
from factory.sandbox.fingerprint import fingerprint
from factory.sandbox.profiles import LanguageProfile
from factory.sandbox.runners.base import Runner, RunResult, RunSpec
from factory.schemas.common import ValidationLevel
from factory.schemas.reports import TestFailure, TestReport

log = logging.getLogger(__name__)

ORDER: tuple[ValidationLevel, ...] = (
    ValidationLevel.compile, ValidationLevel.import_, ValidationLevel.lint,
    ValidationLevel.contract, ValidationLevel.acceptance)
TEST_LEVELS = {"contract", "acceptance"}
TOOL_MISSING_CODES = {127, 9009}
TOOL_MISSING_TEXT = re.compile(
    r"command not found|is not recognized as an internal or external command|"
    r"No module named|not found$", re.IGNORECASE | re.MULTILINE)
_COMPILER_ERROR = re.compile(r": error\b|\berror(?: [A-Z]+\d+)?:|^\[ERROR\] \S+\.\w+:")
_ERROR_LINE = re.compile(r"\b(?:\w*Error|error|ERROR|SyntaxError|Exception)\b")


@dataclass
class LadderState:
    level_reached: ValidationLevel | None = None
    counts: junit.Counts = field(default_factory=junit.Counts)
    failures: list[TestFailure] = field(default_factory=list)
    cases: list[junit.CaseResult] = field(default_factory=list)
    duration_s: float = 0.0
    failed: bool = False


def _clean(text: str) -> str:
    return redact(text, "file").text


def _tail(output: str, lines: int = junit.TRACE_LINES) -> str:
    return "\n".join(output.rstrip("\n").splitlines()[-lines:])


def _first_error_line(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in lines:
        if _COMPILER_ERROR.search(line):
            return line
    for line in reversed(lines):
        if _ERROR_LINE.search(line):
            return line
    return lines[-1] if lines else "no output"


def step_failure(test_id: str, output: str, message: str | None = None) -> TestFailure:
    """A failure for a non-test step (compile, import, lint, test command crash)."""
    message = (message or _first_error_line(output))[: junit.MESSAGE_CHARS]
    file, line = junit.locate(output, test_id)
    return TestFailure(test_id=test_id, file=file, line=line, message=_clean(message),
                       trace_tail=_clean(_tail(output)), fingerprint=fingerprint(test_id, message))


def tool_missing(result: RunResult) -> bool:
    return result.exit_code in TOOL_MISSING_CODES or (
        result.exit_code != 0 and bool(TOOL_MISSING_TEXT.search(result.output[-2000:]))
        and len(result.output.strip().splitlines()) <= 3)


class Ladder:
    def __init__(self, runner: Runner, timeouts: Timeouts | None = None) -> None:
        self.runner = runner
        self.timeouts = timeouts or Timeouts()

    def _spec(self, command: str, env: dict[str, str], context: dict) -> RunSpec:
        return RunSpec(command=command, env=env, image=context["image"], network="none",
                       total_timeout_s=self.timeouts.sandbox_total_s,
                       stall_timeout_s=self.timeouts.sandbox_stall_s,
                       labels=context["labels"], tools=context["tools"])

    def run(self, workspace: Path, profile: LanguageProfile, levels: list[ValidationLevel],
            out_dir: Path, *, test_ids: list[str] | None = None,
            criteria_ids: list[str] | None = None,
            labels: dict[str, str] | None = None) -> TestReport:
        wanted = [level for level in ORDER if level in {ValidationLevel(v) for v in levels}]
        if not wanted:
            raise SandboxError(f"no runnable validation level in {list(levels)}")
        workspace = Path(workspace)
        builder = CommandBuilder(profile, workspace, self.runner.target(workspace, out_dir))
        image = image_for(profile, workspace)
        state = LadderState()
        context = {"labels": labels or {}, "image": image, "tools": profile.host_tools}
        for level in wanted:
            state.level_reached = level
            if level.value in TEST_LEVELS:
                contract = level == ValidationLevel.contract
                # The contract level selects contract tests itself; test ids apply to the
                # acceptance level.
                test = builder.test(None if contract else test_ids, contract=contract)
                if test is not None:
                    self._test_level(level, test, workspace, out_dir, profile, state, context)
            else:
                command = {"compile": builder.compile, "import": builder.import_check,
                           "lint": builder.lint}[level.value]()
                if command is not None:
                    self._check_level(level, command, builder.env(), workspace, out_dir,
                                      profile, state, context)
            if state.failed:
                break
        return TestReport(
            passed=state.counts.passed, failed=state.counts.failed, errors=state.counts.errors,
            skipped=state.counts.skipped, duration_s=round(state.duration_s, 3),
            failures=state.failures, level_reached=state.level_reached,
            criteria_coverage=criteria_coverage(state.cases, criteria_ids),
            isolation=self.runner.isolation,
            passed_ids=[case.test_id for case in state.cases if case.status == "pass"])

    def _exec(self, command: str, env: dict[str, str], workspace: Path, out_dir: Path,
              state: LadderState, context: dict) -> RunResult:
        result = self.runner.run(self._spec(command, env, context), workspace, out_dir)
        state.duration_s += result.duration_s
        return result

    def _check_level(self, level: ValidationLevel, command: str, env: dict[str, str],
                     workspace: Path, out_dir: Path, profile: LanguageProfile,
                     state: LadderState, context: dict) -> None:
        result = self._exec(command, env, workspace, out_dir, state, context)
        if level == ValidationLevel.lint:
            self._lint(result, profile, state)
            return
        if result.exit_code not in profile.ok_codes(level.value):
            state.failed = True
            state.counts = junit.Counts(errors=1)
            state.failures = [step_failure(level.value, result.output)]

    def _lint(self, result: RunResult, profile: LanguageProfile, state: LadderState) -> None:
        assert profile.lint is not None
        if result.exit_code == 0:
            return
        if tool_missing(result):
            log.warning("lint tool missing; lint level passed over",
                        extra={"fields": {"profile": profile.id}})
            return
        pattern = re.compile(profile.lint.finding_pattern)
        blocking: list[TestFailure] = []
        for line in result.output.splitlines():
            match = pattern.match(line.strip())
            if not match:
                continue
            code = match.group("code")
            if profile.lint.blocking and not code.startswith(tuple(profile.lint.blocking)):
                continue
            test_id = f"lint::{code}"
            message = f"{code} {match.group('message')}"
            blocking.append(TestFailure(
                test_id=test_id, file=match.group("path").replace("\\", "/"),
                line=int(match.group("line")), message=_clean(message[: junit.MESSAGE_CHARS]),
                trace_tail=_clean(line.strip()), fingerprint=fingerprint(test_id, message)))
        if blocking:
            state.failed = True
            state.counts = junit.Counts(failed=len(blocking))
            state.failures = blocking

    def _test_level(self, level: ValidationLevel, test: TestCommand, workspace: Path,
                    out_dir: Path, profile: LanguageProfile, state: LadderState,
                    context: dict) -> None:
        junit_root = workspace if test.junit_in_workspace else out_dir
        if out_dir.exists():
            shutil.rmtree(out_dir, ignore_errors=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        if test.junit_in_workspace and test.junit_glob:
            for stale in workspace.glob(test.junit_glob):   # reports of an earlier run
                if stale.is_file() and not stale.is_symlink():
                    stale.unlink()
        result = self._exec(test.command, test.env, workspace, out_dir, state, context)
        files = sorted(junit_root.glob(test.junit_glob)) if test.junit_glob else []
        parsed = junit.parse_results(files) if files else junit.JUnitResult()
        state.counts, state.failures, state.cases = parsed.counts, parsed.failures, parsed.cases
        exit_ok = result.exit_code in profile.ok_codes(level.value)
        if not exit_ok and not parsed.failures:
            state.counts.errors += 1
            state.failures = [step_failure(
                level.value, result.output,
                f"test command exited with code {result.exit_code}")]
        if not files and exit_ok and result.exit_code != 0:
            # Without a report, a non-zero code is the only evidence; never call it a pass.
            state.counts.errors += 1
            state.failures = [step_failure(
                level.value, result.output,
                f"test command exited with code {result.exit_code} and wrote no report")]
        state.failed = bool(state.counts.failed or state.counts.errors)
