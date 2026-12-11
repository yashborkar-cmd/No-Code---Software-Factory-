"""T02-05: criteria coverage from test ids (AC-M02-10)."""

import pytest

from factory.sandbox.coverage import apply_criteria, criteria_coverage, criteria_in
from factory.sandbox.junit import CaseResult


@pytest.mark.parametrize(("test_id", "expected"), [
    ("tests.test_leave::test_ac_1_create", {"AC-1"}),
    ("leave api AC-2 rejects overlap", {"AC-2"}),
    ("Leave.Tests::AC_12_Something", {"AC-12"}),
    ("test_Ac-3_and_ac_4", {"AC-3", "AC-4"}),
    ("test_trac_1_not_a_criterion", set()),
    ("test_ac_x", set()),
    ("test_ac_1_vs_ac_12", {"AC-1", "AC-12"}),
])
def test_ac_m02_10_criteria_in(test_id, expected):
    assert criteria_in(test_id) == expected


def test_ac_m02_10_pass_fail_untested():
    cases = [
        CaseResult("t::test_ac_1_a", "pass"),
        CaseResult("t::test_ac_1_b", "pass"),
        CaseResult("t::test_ac_2_a", "pass"),
        CaseResult("t::test_ac_2_b", "fail"),
        CaseResult("t::test_ac_3", "error"),
        CaseResult("t::test_ac_4", "skipped"),
        CaseResult("t::test_other", "fail"),
    ]
    result = criteria_coverage(cases, ["AC-1", "AC-2", "AC-3", "AC-4", "AC-5"])
    assert result == {"AC-1": "pass", "AC-2": "fail", "AC-3": "fail", "AC-4": "untested",
                      "AC-5": "untested"}


def test_ac_m02_10_criteria_found_but_not_listed_are_included():
    assert criteria_coverage([CaseResult("test_ac_7", "pass")]) == {"AC-7": "pass"}


def test_ac_m02_10_apply_criteria_adds_untested():
    from factory.schemas.reports import TestReport

    report = TestReport(passed=1, failed=0, errors=0, skipped=0, duration_s=0.1, failures=[],
                        level_reached="acceptance", criteria_coverage={"AC-1": "pass"},
                        isolation="subprocess")
    updated = apply_criteria(report, ["AC-1", "AC-2"])
    assert updated.criteria_coverage == {"AC-1": "pass", "AC-2": "untested"}
    assert report.criteria_coverage == {"AC-1": "pass"}


def test_lowercase_criterion_ids_are_normalised():
    assert criteria_coverage([], ["ac-3"]) == {"AC-3": "untested"}
