"""T02-08: validation ladder (AC-M02-05), driven by a scripted fake runner."""

import json
from pathlib import Path

import pytest

from factory.core.errors import SandboxError
from factory.sandbox.commands import Target
from factory.sandbox.ladder import Ladder
from factory.sandbox.runners.base import RunResult, RunSpec

PYTEST_XML = """<testsuite><testcase classname="tests.test_a" name="test_ac_1_ok" time="0.5"/>
<testcase classname="tests.test_a" name="test_ac_2_bad" time="0.25"><failure message="boom">
tests/test_a.py:9: AssertionError</failure></testcase></testsuite>"""
PASS_XML = '<testsuite><testcase classname="tests.test_a" name="test_ac_1_ok" time="0.5"/>' \
           "</testsuite>"


class FakeRunner:
    """Answers by the first word pattern found in the command."""

    isolation = "subprocess"

    def __init__(self, script: dict[str, tuple[int, str, str | None]]) -> None:
        self.script = script
        self.specs: list[RunSpec] = []

    def target(self, workspace: Path, out_dir: Path) -> Target:
        return Target(work=str(workspace), out=str(out_dir), pathsep=":", shell="sh")

    def run(self, spec: RunSpec, workspace: Path, out_dir: Path) -> RunResult:
        self.specs.append(spec)
        for key, (code, output, xml) in self.script.items():
            if key in spec.command:
                if xml is not None:
                    (out_dir / "junit.xml").write_text(xml, encoding="utf-8")
                return RunResult(exit_code=code, output=output, duration_s=0.1)
        raise AssertionError(f"unexpected command {spec.command}")

    def commands(self) -> list[str]:
        return [s.command.split()[2] if s.command.startswith("python -m") else
                s.command.split()[0] for s in self.specs]


OK = {"compileall": (0, "", None), "--collect-only": (0, "2 tests collected", None),
      "ruff": (0, "", None), "--junitxml": (1, "1 failed", PYTEST_XML)}


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "work").mkdir()
    return tmp_path / "work"


def _ladder(script, levels, ws, **kwargs):
    from factory.core.policy import Features
    from factory.sandbox.profiles import LanguageRegistry

    from .conftest import CONFIG_DIR

    profile = LanguageRegistry(CONFIG_DIR, Features()).get("python")
    runner = FakeRunner(script)
    report = Ladder(runner).run(ws, profile, levels, ws.parent / "out", **kwargs)
    return report, runner


def test_ac_m02_05_runs_levels_in_order(ws):
    report, runner = _ladder(OK, ["acceptance", "lint", "compile", "import"], ws)
    assert runner.commands() == ["compileall", "pytest", "ruff", "pytest"]
    assert report.level_reached == "acceptance"
    assert (report.passed, report.failed) == (1, 1)
    assert report.failures[0].test_id == "tests.test_a::test_ac_2_bad"
    assert report.duration_s == pytest.approx(0.4)
    assert report.isolation == "subprocess"


def test_ac_m02_05_stops_at_failing_compile(ws):
    script = {**OK, "compileall": (1, '  File "app/x.py", line 3\n    def (\nSyntaxError: '
                                      "invalid syntax", None)}
    report, runner = _ladder(script, ["compile", "import", "lint", "acceptance"], ws)
    assert runner.commands() == ["compileall"]
    assert report.level_reached == "compile"
    assert report.errors == 1
    [failure] = report.failures
    assert failure.test_id == "compile"
    assert failure.message == "SyntaxError: invalid syntax"
    assert (failure.file, failure.line) == ("app/x.py", 3)


def test_ac_m02_05_stops_at_failing_import(ws):
    script = {**OK, "--collect-only": (2, "ERROR collecting tests/test_a.py\n"
                                          "E   ModuleNotFoundError: No module named 'app'",
                                       None)}
    report, runner = _ladder(script, ["compile", "import", "acceptance"], ws)
    assert report.level_reached == "import"
    assert runner.commands() == ["compileall", "pytest"]
    assert "ModuleNotFoundError" in report.failures[0].message


def test_ac_m02_05_import_with_no_tests_passes(ws):
    script = {**OK, "--collect-only": (5, "no tests ran", None)}
    report, _ = _ladder(script, ["import"], ws)
    assert report.level_reached == "import" and report.failures == []


def test_ac_m02_05_blocking_lint_fails_and_warnings_do_not(ws):
    warnings = (1, "app/a.py:1:1: F401 `os` imported but unused\nFound 1 error.", None)
    report, _ = _ladder({**OK, "ruff": warnings}, ["lint", "acceptance"], ws)
    assert report.level_reached == "acceptance"
    blocking = (1, "app/a.py:4:5: F821 Undefined name `x`\napp/a.py:1:1: F401 unused\n", None)
    report, runner = _ladder({**OK, "ruff": blocking}, ["lint", "acceptance"], ws)
    assert report.level_reached == "lint"
    assert runner.commands() == ["ruff"]
    [failure] = report.failures
    assert (failure.test_id, failure.file, failure.line) == ("lint::F821", "app/a.py", 4)


def test_ac_m02_05_missing_lint_tool_is_passed_over(ws):
    missing = (127, "sh: 1: ruff: not found", None)
    report, _ = _ladder({**OK, "ruff": missing}, ["lint", "acceptance"], ws)
    assert report.level_reached == "acceptance"


def test_ac_m02_05_contract_failure_stops_before_acceptance(ws):
    report, runner = _ladder(OK, ["contract", "acceptance"], ws)
    assert report.level_reached == "contract"
    assert len(runner.specs) == 1 and "-k contract" in runner.specs[0].command


def test_ac_m02_05_contract_then_acceptance(ws):
    script = {"--junitxml": (0, "1 passed", PASS_XML)}
    report, runner = _ladder(script, ["contract", "acceptance"], ws, criteria_ids=["AC-1",
                                                                                     "AC-3"])
    assert report.level_reached == "acceptance"
    assert len(runner.specs) == 2
    assert report.criteria_coverage == {"AC-1": "pass", "AC-3": "untested"}


def test_ac_m02_05_coverage_from_failing_run(ws):
    report, _ = _ladder(OK, ["acceptance"], ws, criteria_ids=["AC-1", "AC-2"])
    assert report.criteria_coverage == {"AC-1": "pass", "AC-2": "fail"}


def test_passed_ids_list_passing_cases_in_failure_id_format(ws):
    """M03 contract request: passing case ids, same format as `TestFailure.test_id`."""
    report, _ = _ladder(OK, ["acceptance"], ws)
    assert report.passed_ids == ["tests.test_a::test_ac_1_ok"]
    assert report.failures[0].test_id == "tests.test_a::test_ac_2_bad"
    assert report.failures[0].test_id not in report.passed_ids


def test_passed_ids_empty_without_a_test_level(ws):
    report, _ = _ladder(OK, ["compile"], ws)
    assert report.passed_ids == []


def test_ac_m02_05_test_crash_without_report_is_an_error(ws):
    report, _ = _ladder({"--junitxml": (2, "INTERNALERROR boom", None)}, ["acceptance"], ws)
    assert report.errors == 1 and report.failures[0].test_id == "acceptance"


def test_ac_m02_05_exit_one_without_report_is_not_a_pass(ws):
    report, _ = _ladder({"--junitxml": (1, "failed somehow", None)}, ["acceptance"], ws)
    assert report.errors == 1


def test_ac_m02_05_preview_only_is_rejected(ws):
    with pytest.raises(SandboxError):
        _ladder(OK, ["preview"], ws)


def test_test_ids_reach_the_command(ws):
    _, runner = _ladder({"--junitxml": (0, "", PASS_XML)}, ["acceptance"], ws,
                        test_ids=["tests/test_a.py::test_ac_1_ok"])
    assert runner.specs[0].command.endswith("-k test_ac_1_ok")


def test_specs_carry_no_network_and_labels(ws):
    _, runner = _ladder(OK, ["compile"], ws, labels={"factory.run": "r1"})
    spec = runner.specs[0]
    assert spec.network == "none" and spec.labels == {"factory.run": "r1"}
    assert spec.image == "python:3.12-slim"
    assert json.loads(json.dumps(spec.env))["PYTHONPATH"]


@pytest.mark.parametrize(("output", "message", "where"), [
    ("Build started\n/work/Leave.cs(5,37): error CS0246: The type 'DateOnly' was not found "
     "[/work/x.csproj]\n    0 Warning(s)\n    6 Error(s)",
     "/work/Leave.cs(5,37): error CS0246: The type 'DateOnly' was not found [/work/x.csproj]",
     ("Leave.cs", 5)),
    ("[INFO] Compiling 2 source files\n[ERROR] /work/src/main/java/A.java:[12,5] cannot find "
     "symbol\n[ERROR] Failed to execute goal",
     "[ERROR] /work/src/main/java/A.java:[12,5] cannot find symbol",
     ("src/main/java/A.java", 12)),
])
def test_compiler_errors_are_located(output, message, where):
    from factory.sandbox.ladder import step_failure

    failure = step_failure("compile", output)
    assert failure.message == message
    assert (failure.file, failure.line) == where
