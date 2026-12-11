"""T07-04 (AC-M07-02, AC-M07-03, AC-M07-01, AC-M07-08): build_delivery."""

from __future__ import annotations

import zipfile
from pathlib import Path

from factory.core.errors import SandboxError
from factory.delivery import build_delivery
from factory.delivery.labels import compute_labels, pass_rate
from factory.orchestration.fakes import FakeSandbox
from factory.schemas.reports import ReviewIssue, ReviewReport, TestFailure, TestReport
from factory.storage.repos import EventLog
from tests.workflow.conftest import TODO_REQUEST, run_request

from .conftest import FAKE_KEY, make_run, passing


def report(**over) -> TestReport:
    data = dict(passed=1, failed=0, errors=0, skipped=0, duration_s=0.1, failures=[],
                level_reached="acceptance", isolation="docker", criteria_coverage={},
                passed_ids=[])
    data.update(over)
    return TestReport(**data)


# ---- AC-M07-02 -------------------------------------------------------------------------

def test_pass_rate_is_passed_over_total_or_none():
    assert pass_rate(None) is None and pass_rate(report()) is None
    assert pass_rate(report(criteria_coverage={"AC-1": "pass", "AC-2": "fail",
                                               "AC-3": "untested", "AC-4": "pass"})) == 0.5


def labels_for(**kw):
    state = {"labels": kw.pop("incoming", []), "stop_reason": kw.pop("stop", None)}
    defaults = dict(report=passing(), review=None, route="feature", status="done")
    defaults.update(kw)
    return [lb.value for lb in compute_labels(state, **defaults)]


def test_ac_m07_02_labels_for_full_partial_unsafe_and_unverified():
    assert labels_for() == []                                              # full
    assert labels_for(stop="budget") == ["partial"]                        # partial
    assert labels_for(status="partial") == ["partial"]
    blocking = ReviewReport(issues=[ReviewIssue(severity="blocking", category="secret",
                                                file="a.py", line=1, message="m",
                                                source="static")])
    assert labels_for(review=blocking) == ["unsafe"]                       # unsafe
    assert labels_for(outgoing_blocked=True) == ["unsafe"]
    assert labels_for(report=None) == ["unverified"]                       # unverified
    assert labels_for(report=report(passed=0)) == ["unverified"]
    assert labels_for(report=None, route="analysis_only") == []
    assert labels_for(incoming=["needs_review", "bogus"]) == ["needs_review"]


def test_ac_m07_02_build_delivery_stores_rate_and_labels(deps):
    run, state = make_run(deps)
    state["test_report"] = report(criteria_coverage={"AC-1": "pass", "AC-2": "fail"},
                                  failed=1, failures=[TestFailure(
                                      test_id="t::test_ac_2", file=None, line=None, message="x",
                                      trace_tail="", fingerprint="f")])
    state["stop_reason"] = "budget"
    state["run_status"] = "partial"
    delivery = build_delivery(run.id, state, deps)
    assert delivery.pass_rate == 0.5 and [lb.value for lb in delivery.labels] == ["partial"]
    assert deps.deliveries.get(run.id) == delivery


# ---- AC-M07-01 -------------------------------------------------------------------------

def test_ac_m07_01_files_are_written(deps):
    run, state = make_run(deps, main={"app/main.py": "print(2)\n", ".env": "A=1\n"})
    state["test_report"] = passing()
    delivery = build_delivery(run.id, state, deps)
    folder = Path(delivery.report_path).parent
    assert (folder / "report.md").is_file() and (folder / "report.html").is_file()
    with zipfile.ZipFile(delivery.zip_path) as z:
        names = z.namelist()
    assert "app/main.py" in names and "FACTORY_REPORT.md" in names and ".env" not in names
    assert b"\r\n" not in (folder / "report.md").read_bytes()


async def test_ac_m07_01_finished_mock_run_produces_report_html_and_zip(deps):
    run, _outcome = await run_request(deps, TODO_REQUEST)
    delivery = deps.deliveries.get(run.id)
    folder = Path(delivery.report_path).parent
    assert {p.name for p in folder.iterdir()} == {"report.md", "report.html", "project.zip"}
    with zipfile.ZipFile(delivery.zip_path) as z:
        names = z.namelist()
    assert not [n for n in names if n.split("/")[0] in {"node_modules", ".venv", ".env"}
                or "__pycache__" in n or ".pytest_cache" in n]
    text = (folder / "report.md").read_text(encoding="utf-8")
    assert "AC-1" in text and "## Metrics" in text and "Dockerfile" in text
    assert {"Dockerfile", "compose.yml", ".github/workflows/ci.yml", "README.md"} <= set(names)


# ---- AC-M07-03 -------------------------------------------------------------------------

class BrokenPreview(FakeSandbox):
    def start_preview(self, workspace, profile, run_id):
        raise SandboxError("docker is not running")


class FailingSmoke(FakeSandbox):
    def run_smoke(self, handle, endpoints):
        return report(passed=1, failed=1, level_reached="preview", failures=[TestFailure(
            test_id="GET /notes", file=None, line=None, message="500", trace_tail="",
            fingerprint="f")])


def test_ac_m07_03_preview_failure_is_in_the_report_not_raised(deps):
    deps.sandbox = BrokenPreview()
    run, state = make_run(deps)
    state["test_report"] = passing()
    delivery = build_delivery(run.id, state, deps)
    assert delivery.preview_url is None and delivery.zip_path
    text = Path(delivery.report_path).read_text(encoding="utf-8")
    assert "preview did not start" in text and "docker is not running" in text
    kinds = [e.kind for e in EventLog(deps.conn).since(run.project_id)]
    assert "delivery.preview_failed" in kinds


def test_smoke_failure_is_recorded_and_the_preview_url_kept(deps):
    deps.sandbox = FailingSmoke()
    run, state = make_run(deps)
    state["test_report"] = passing()
    delivery = build_delivery(run.id, state, deps)
    assert delivery.preview_url == "http://127.0.0.1:18080"
    assert "smoke test failed" in Path(delivery.report_path).read_text(encoding="utf-8")


def test_preview_and_smoke_run_through_the_sandbox_client(deps):
    run, state = make_run(deps)
    state["test_report"] = passing()
    delivery = build_delivery(run.id, state, deps)
    assert delivery.preview_url == "http://127.0.0.1:18080"
    text = Path(delivery.report_path).read_text(encoding="utf-8")
    assert "smoke test passed" in text and "http://127.0.0.1:18080" in text


def test_analysis_only_run_has_report_but_no_preview_or_zip(deps):
    run, state = make_run(deps, route="analysis_only", mode="analysis_only")
    state["plan"] = None
    delivery = build_delivery(run.id, state, deps)
    assert delivery.zip_path is None and delivery.preview_url is None
    assert Path(delivery.report_path).is_file()
    assert deps.sandbox.previews == []


# ---- idempotence -----------------------------------------------------------------------

class UniquePreviews(FakeSandbox):
    """Like the real sandbox, every preview gets a new id."""

    count = 0

    def start_preview(self, workspace, profile, run_id):
        handle = super().start_preview(workspace, profile, run_id)
        UniquePreviews.count += 1
        renamed = handle.model_copy(update={"id": f"preview-u{UniquePreviews.count}"})
        self.previews[-1] = renamed
        return renamed


def test_rebuilding_overwrites_files_and_row_and_replaces_the_preview(deps):
    deps.sandbox = UniquePreviews()
    run, state = make_run(deps)
    state["test_report"] = passing()
    first = build_delivery(run.id, state, deps)
    second = build_delivery(run.id, state, deps)
    assert first.report_path == second.report_path
    assert len(deps.sandbox.previews) == 1
    running = deps.conn.execute("SELECT COUNT(*) FROM previews WHERE status='running'"
                                ).fetchone()[0]
    assert running == 1
    assert deps.conn.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0] == 1


# ---- AC-M07-08 (build part) ----------------------------------------------------------------

def test_ac_m07_08_introduced_key_sets_unsafe_and_zip_has_the_placeholder(deps):
    run, state = make_run(deps, main={"app/main.py": f'print(1)\nAPI_KEY = "{FAKE_KEY}"\n'})
    state["test_report"] = passing()
    delivery = build_delivery(run.id, state, deps)
    assert "unsafe" in [lb.value for lb in delivery.labels]
    with zipfile.ZipFile(delivery.zip_path) as z:
        stored = z.read("app/main.py").decode()
        every = b"".join(z.read(n) for n in z.namelist())
    assert FAKE_KEY not in stored and "[REDACTED:" in stored
    assert FAKE_KEY.encode() not in every
    folder = Path(delivery.report_path).parent
    for name in ("report.md", "report.html"):
        assert FAKE_KEY not in (folder / name).read_text(encoding="utf-8")
    assert "app/main.py" in (folder / "report.md").read_text(encoding="utf-8")
    events = EventLog(deps.conn).since(run.project_id)
    assert any(e.kind == "delivery.blocked" for e in events)
    assert FAKE_KEY not in repr([e.data for e in events])


# ---- AC-M07-08 (report part) ---------------------------------------------------------------

def test_ac_m07_08_report_shows_sensitive_counts_and_findings_without_values(deps):
    from factory.core.redaction import fingerprint
    from factory.schemas.security import SecretFinding

    from .conftest import OLD_KEY

    finding = SecretFinding(kind="api_key", location="file", path="config/settings.py",
                            line=7, fingerprint=fingerprint(OLD_KEY),
                            placeholder="[REDACTED:api_key_1]")
    run, state = make_run(deps, findings=[finding])
    for kind in ("api_key", "api_key", "password"):
        deps.events.append(state["project_id"],
                           state["epic_key"], "redaction",
                           {"kind": kind, "placeholder": "[REDACTED:x_1]",
                            "location": "request", "run_id": run.id}, "user")
    deps.events.append(state["project_id"], None, "redaction",       # another run's request
                       {"kind": "jwt", "placeholder": "[REDACTED:jwt_1]",
                        "location": "request", "run_id": "other-run"}, "user")
    state["test_report"] = passing()
    delivery = build_delivery(run.id, state, deps)
    folder = Path(delivery.report_path).parent
    md = (folder / "report.md").read_text(encoding="utf-8")
    html = (folder / "report.html").read_text(encoding="utf-8")
    assert "In your request: api_key: 2, password: 1" in md
    assert "In the repository: api_key: 1" in md
    assert "api_key in config/settings.py, line 7" in md and "environment variables" in md
    assert "jwt" not in md
    for text in (md, html):
        assert OLD_KEY not in text and fingerprint(OLD_KEY) not in text
