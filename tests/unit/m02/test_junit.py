"""T02-03: JUnit parser for pytest, jest-junit, Surefire and dotnet (AC-M02-03)."""

import pytest

from factory.sandbox import junit


@pytest.fixture
def junit_dir(fixtures_dir):
    return fixtures_dir / "junit"


def test_ac_m02_03_pytest(junit_dir):
    counts, failures = junit.parse([junit_dir / "pytest.xml"])
    assert (counts.passed, counts.failed, counts.errors, counts.skipped) == (2, 1, 1, 1)
    assert counts.duration_s == pytest.approx(0.033, abs=1e-6)
    by_id = {f.test_id: f for f in failures}
    failure = by_id["tests.test_leave::test_ac_2_reject_overlap"]
    assert failure.message == "AssertionError: assert 400 == 409"
    assert (failure.file, failure.line) == ("tests/test_leave.py", 21)
    error = by_id["tests.test_db::test_connection"]
    assert (error.file, error.line) == ("tests/conftest.py", 9)


def test_ac_m02_03_jest_junit(junit_dir):
    counts, failures = junit.parse([junit_dir / "jest-junit.xml"])
    assert (counts.passed, counts.failed, counts.errors, counts.skipped) == (2, 1, 0, 0)
    [failure] = failures
    assert failure.test_id == "leave api AC-2 rejects an overlapping leave"
    assert failure.message.startswith("Error: expect(received).toBe(expected)")
    assert (failure.file, failure.line) == ("test/leave.test.js", 14)


def test_ac_m02_03_surefire(junit_dir):
    counts, failures = junit.parse([junit_dir / "surefire.xml"])
    assert (counts.passed, counts.failed, counts.errors, counts.skipped) == (1, 1, 1, 1)
    by_id = {f.test_id: f for f in failures}
    failure = by_id["com.acme.leave.LeaveServiceTest::AC_2_rejectsOverlap"]
    assert failure.message == "expected: <409> but was: <400>"
    assert (failure.file, failure.line) == ("LeaveServiceTest.java", 31)


def test_ac_m02_03_dotnet(junit_dir):
    counts, failures = junit.parse([junit_dir / "dotnet.xml"])
    assert (counts.passed, counts.failed, counts.errors, counts.skipped) == (1, 1, 0, 1)
    [failure] = failures
    assert failure.test_id == "Leave.Tests.LeaveTests::AC_2_RejectsOverlap"
    assert failure.message.startswith("Assert.Equal() Failure")
    assert (failure.file, failure.line) == ("tests/LeaveTests.cs", 25)


def test_ac_m02_03_several_files_are_summed(junit_dir):
    counts, failures = junit.parse(sorted(junit_dir.glob("*.xml")))
    assert counts.total == 5 + 3 + 4 + 3
    assert len(failures) == 2 + 1 + 2 + 1


def test_cases_carry_status(junit_dir):
    result = junit.parse_results([junit_dir / "pytest.xml"])
    statuses = {c.test_id: c.status for c in result.cases}
    assert statuses["tests.test_leave::test_ac_1_create_leave"] == "pass"
    assert statuses["tests.test_leave::test_ac_3_later"] == "skipped"
    assert statuses["tests.test_db::test_connection"] == "error"


def test_trace_tail_is_at_most_30_lines(tmp_path):
    body = "\n".join(f"line {i}" for i in range(100))
    xml = (f'<testsuite><testcase classname="c" name="t"><failure message="boom">{body}'
           "</failure></testcase></testsuite>")
    (tmp_path / "r.xml").write_text(xml, encoding="utf-8")
    _, [failure] = junit.parse([tmp_path / "r.xml"])
    lines = failure.trace_tail.splitlines()
    assert len(lines) == 30 and lines[-1] == "line 99"


def test_secrets_in_failures_are_redacted(tmp_path):
    key = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
    xml = (f'<testsuite><testcase classname="c" name="t"><failure message="key {key}">'
           f"token={key}</failure></testcase></testsuite>")
    (tmp_path / "r.xml").write_text(xml, encoding="utf-8")
    _, [failure] = junit.parse([tmp_path / "r.xml"])
    assert key not in failure.model_dump_json()
    assert "[REDACTED:" in failure.message


def test_broken_xml_raises_sandbox_error(tmp_path):
    from factory.core.errors import SandboxError

    (tmp_path / "r.xml").write_text("<testsuite><testcase", encoding="utf-8")
    with pytest.raises(SandboxError):
        junit.parse([tmp_path / "r.xml"])


def test_no_files_gives_zero_counts():
    counts, failures = junit.parse([])
    assert counts.total == 0 and failures == []
