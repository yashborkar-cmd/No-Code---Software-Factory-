"""T07-01: the report renders the same content as markdown and HTML."""

from __future__ import annotations

from datetime import UTC, datetime

from factory.delivery.data import (
    ChangedFile,
    CriterionRow,
    Metrics,
    ParkedTask,
    RepoFinding,
    ReportData,
    Sensitive,
)
from factory.delivery.report import render_report, summary_markdown
from factory.schemas.specs import ArchitectureSpec, Endpoint, ModuleSpec


def make_data(**over) -> ReportData:
    base = dict(
        run_id="r1", title="LM-1: Add notes", request="Add a notes page <b>now</b>",
        route="feature", status="partial", labels=["needs_review"], pass_rate=0.5,
        stop_reason="budget", preview_url="http://localhost:9000",
        preview_expires=datetime(2026, 1, 1, tzinfo=UTC),
        criteria=[CriterionRow("AC-1", "Create a note", ["tests/test_a.py::test_ac_1"], "pass"),
                  CriterionRow("AC-2", "List | notes", [], "untested")],
        assumptions=["Notes are plain text"],
        architecture=ArchitectureSpec(
            stack="fastapi", modules=[ModuleSpec(name="notes", files=["app/notes.py"],
                                                 depends_on=[])],
            tables=[], endpoints=[Endpoint(method="GET", path="/notes", request_schema=None,
                                           response_schema=None, status_codes=[200],
                                           criteria_ids=["AC-1"])],
            file_layout=[], security_notes=[]),
        changed=[ChangedFile("app/notes.py", "added", 12, 0)],
        parked=[ParkedTask("T2", "Export", "fix loop stopped")],
        metrics=Metrics(calls=3, cache_hits=1, input_tokens=100, output_tokens=40,
                        token_sources=["provider"], cost_usd=None, unknown_cost_calls=2,
                        seconds=12.5, retries=1, agents_run=["developer"],
                        agents_skipped=["architect"]),
        sensitive=Sensitive(request_counts={"api_key": 1}, repository_counts={"password": 1},
                            repository_findings=[RepoFinding("password", "config.py", 4)]),
    )
    base.update(over)
    return ReportData(**base)


def test_markdown_has_every_section():
    md, _html = render_report(make_data())
    for heading in ("## Summary", "## Criteria and tests", "## Assumptions", "## Architecture",
                    "## Changed files", "## Parked tasks", "## Metrics", "## Sensitive data"):
        assert heading in md
    assert "| AC-1 | Create a note |" in md
    assert "needs_review" in md and "50%" in md
    assert "http://localhost:9000" in md


def test_html_matches_and_escapes():
    md, html = render_report(make_data())
    assert "<table" in html and "Criteria and tests" in html
    assert "<b>now</b>" not in html and "&lt;b&gt;now&lt;/b&gt;" in html
    assert "AC-2" in html and "AC-2" in md


def test_table_cells_survive_pipes():
    md, _ = render_report(make_data())
    assert "List \\| notes" in md


def test_unknown_cost_and_token_source_are_labelled():
    md, _ = render_report(make_data())
    assert "unknown" in md.lower() and "provider" in md
    assert "$0" not in md


def test_known_cost_is_labelled_with_its_source():
    data = make_data(metrics=Metrics(calls=1, input_tokens=5, output_tokens=5,
                                     token_sources=["estimated"], cost_usd=0.0123))
    md, _ = render_report(data)
    assert "$0.0123" in md and "configured price" in md and "estimated" in md


def test_empty_optional_sections_are_stated_not_dropped():
    data = make_data(criteria=[], assumptions=[], architecture=None, parked=[], changed=[],
                     preview_url=None, pass_rate=None, labels=[])
    md, _ = render_report(data)
    assert "No acceptance criteria" in md and "no preview" in md.lower()
    assert "none" in md.lower()


def test_sensitive_section_has_counts_and_locations_but_no_values():
    data = make_data()
    md, html = render_report(data)
    assert "in your request" in md.lower() and "in the repository" in md.lower()
    assert "config.py" in md and "line 4" in md
    assert "environment variables" in md
    assert "config.py" in html


def test_deploy_files_listed_for_new_apps():
    md, _ = render_report(make_data(is_new_app=True, deploy_files=["Dockerfile", "compose.yml"]))
    assert "/docs" in md and "Dockerfile" in md and "compose.yml" in md


def test_summary_markdown_is_the_head_of_the_report():
    md, _ = render_report(make_data())
    summary = summary_markdown(md)
    assert "## Summary" in summary and "## Criteria and tests" in summary
    assert "## Metrics" not in summary
