"""T00-10 / AC-M00-02: every schema exists with exact field names and round-trips JSON."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel, ValidationError

from factory import schemas as s

NOW = datetime(2026, 12, 11, 9, 30, tzinfo=UTC)

EXPECTED_FIELDS: dict[type[BaseModel], set[str]] = {
    s.ProjectSource: {"kind", "url", "branch", "path"},
    s.Project: {"id", "key", "name", "source", "created_at"},
    s.Column: {"name", "type", "nullable", "unique"},
    s.ForeignKey: {"column", "ref_table", "ref_column"},
    s.Table: {"name", "columns", "primary_key", "foreign_keys", "indexes"},
    s.DatabaseProfile: {"engine", "source", "tables", "drift", "digest"},
    s.BaselineResult: {"passed", "failed", "errored", "duration_s"},
    s.ProjectProfile: {"project_id", "fingerprint", "language", "framework", "package_manager",
                       "install_command", "build_command", "test_command", "start_command",
                       "entry_points", "file_count", "outline", "symbol_index_path", "database",
                       "baseline", "mode", "created_at", "secret_findings"},
    s.Requirement: {"id", "text"},
    s.AcceptanceCriterion: {"id", "story_id", "given", "when", "then"},
    s.UserStory: {"id", "as_a", "i_want", "so_that", "criteria_ids"},
    s.ClarifyingQuestion: {"text", "blocking", "impact", "default_answer"},
    s.RequirementsSpec: {"problem", "functional", "non_functional", "stories", "criteria",
                         "assumptions", "questions"},
    s.Endpoint: {"method", "path", "request_schema", "response_schema", "status_codes",
                 "criteria_ids"},
    s.ModuleSpec: {"name", "files", "depends_on"},
    s.ArchitectureSpec: {"stack", "modules", "tables", "endpoints", "file_layout",
                         "security_notes"},
    s.TaskProfile: {"task_type", "complexity", "route", "needs_requirements",
                    "needs_architecture", "agents", "parallel_groups", "validation",
                    "classified_by", "confidence", "reasons"},
    s.DevTask: {"id", "title", "kind", "files", "interfaces", "depends_on", "criteria_ids",
                "ticket_key"},
    s.ImplementationPlan: {"tasks"},
    s.FileBlock: {"path", "content"},
    s.EditBlock: {"path", "search", "replace"},
    s.CodeChange: {"files", "edits", "handoff_note"},
    s.TestFailure: {"test_id", "file", "line", "message", "trace_tail", "fingerprint"},
    s.TestReport: {"passed", "failed", "errors", "skipped", "duration_s", "failures",
                   "level_reached", "criteria_coverage", "isolation", "install_network",
                   "passed_ids"},
    s.ReviewIssue: {"severity", "category", "file", "line", "message", "source"},
    s.ReviewReport: {"issues"},
    s.Message: {"role", "content"},
    s.LLMRequest: {"agent", "messages", "max_tokens", "temperature", "model_tier",
                   "cache_policy", "prompt_version", "run_id", "ticket_key"},
    s.LLMResponse: {"content", "input_tokens", "output_tokens", "total_tokens", "token_source",
                    "model", "latency_ms", "finish_reason", "provider_meta", "cached"},
    s.UsageRecord: {"id", "run_id", "ticket_key", "agent", "model", "attempt", "input_tokens",
                    "output_tokens", "token_source", "cost_usd", "cost_source", "latency_ms",
                    "cache_hit", "status", "error_type", "created_at", "redactions"},
    s.Ticket: {"key", "project_id", "epic_key", "type", "title", "description", "status",
               "ledger_state", "priority", "assignee", "criteria_ids", "attempts", "tokens_in",
               "tokens_out", "cost_usd", "markers", "created_at", "updated_at"},
    s.TicketLink: {"from_key", "to_key", "kind"},
    s.Comment: {"id", "ticket_key", "author", "body", "created_at"},
    s.TicketEvent: {"id", "project_id", "ticket_key", "kind", "data", "actor", "created_at"},
    s.Alert: {"id", "run_id", "ticket_key", "kind", "severity", "question", "evidence",
              "options", "default_option", "deadline", "status", "answer"},
    s.Run: {"id", "project_id", "epic_key", "strategy", "preset", "status", "stop_reason",
            "started_at", "finished_at"},
    s.Job: {"id", "kind", "payload", "status", "attempts", "locked_by", "created_at",
            "updated_at"},
    s.Delivery: {"run_id", "preview_url", "zip_path", "report_path", "pass_rate", "labels",
                 "branch", "pr_url"},
}

EXPECTED_ENUMS = {
    s.TaskType: {"new_app", "feature", "bug_fix", "refactor"},
    s.Complexity: {"simple", "medium", "complex"},
    s.Route: {"bug_fix", "feature", "new_app", "analysis_only"},
    s.AgentName: {"classifier", "analyst", "architect", "planner", "developer", "qa", "reviewer"},
    s.TokenSource: {"provider", "estimated", "unknown"},
    s.CostSource: {"configured_price", "unknown"},
    s.Severity: {"P0", "P1", "P2"},
    s.BudgetPreset: {"lean", "balanced", "thorough"},
    s.Strategy: {"sequential", "adaptive", "parallel"},
    s.ValidationLevel: {"compile", "import", "lint", "contract", "acceptance", "preview"},
    s.SourceKind: {"github", "local", "new"},
    s.LanguageId: {"python", "node", "java", "csharp", "unknown"},
    s.ProjectMode: {"full", "unverified", "analysis_only"},
    s.TicketType: {"epic", "story", "design", "task", "bug"},
    s.TicketStatus: {"todo", "in_progress", "in_review", "resolved", "closed"},
    s.TicketMarker: {"blocked", "escalated", "parked", "unsafe", "unverified"},
    s.LedgerState: {"pending", "ready", "running", "task_check", "retry_queued", "merge_queue",
                    "done", "parked"},
    s.AlertKind: {"provider_failure", "high_impact_ambiguity", "low_pass_rate"},
    s.RunStatus: {"queued", "running", "waiting_human", "done", "partial", "failed"},
    s.JobKind: {"onboard", "run_epic", "resume", "preview", "cleanup", "push_branch",
                "write_back"},
    s.DeliveryLabel: {"needs_review", "unsafe", "partial", "unverified"},
}


def _table() -> s.Table:
    return s.Table(
        name="leave_requests",
        columns=[s.Column(name="id", type="INTEGER", nullable=False, unique=True),
                 s.Column(name="employee_id", type="INTEGER", nullable=False)],
        primary_key=["id"],
        foreign_keys=[s.ForeignKey(column="employee_id", ref_table="employees", ref_column="id")],
        indexes=["ix_leave_employee"],
    )


def _endpoint() -> s.Endpoint:
    return s.Endpoint(method="POST", path="/leave", request_schema={"type": "object"},
                      response_schema=None, status_codes=[201, 422], criteria_ids=["AC-1"])


def samples() -> list[BaseModel]:
    source = s.ProjectSource(kind="github", url="https://github.com/example/leave", branch="main")
    db = s.DatabaseProfile(engine="sqlite", source="sqlite_file", tables=[_table()],
                           digest="leave_requests(id, employee_id)")
    baseline = s.BaselineResult(passed=["t1"], failed=[], errored=[], duration_s=1.5)
    criterion = s.AcceptanceCriterion(id="AC-1", story_id="US-1", given="an employee",
                                      when="they request leave", then="a request is created")
    story = s.UserStory(id="US-1", as_a="employee", i_want="to request leave",
                        so_that="I can rest", criteria_ids=["AC-1"])
    question = s.ClarifyingQuestion(text="Half days?", blocking=False, impact="low",
                                    default_answer="No")
    task = s.DevTask(id="T1", title="Leave API", kind="backend", files=["app/leave.py"],
                     interfaces=["POST /leave"], depends_on=[], criteria_ids=["AC-1"],
                     ticket_key="LM-6")
    failure = s.TestFailure(test_id="tests/test_leave.py::test_create", file="tests/test_leave.py",
                            line=12, message="assert 500 == 201", trace_tail="...",
                            fingerprint="abc123")
    issue = s.ReviewIssue(severity="minor", category="style", file="app/leave.py", line=None,
                          message="long function", source="static")
    message = s.Message(role="user", content="hello")
    return [
        source,
        s.ProjectSource(kind="new"),
        s.Project(id="p1", key="LM", name="Leave management", source=source, created_at=NOW),
        _table(),
        s.Column(name="id", type="INTEGER", nullable=False),
        s.ForeignKey(column="a", ref_table="b", ref_column="c"),
        db,
        baseline,
        s.ProjectProfile(project_id="p1", fingerprint="sha", language="python",
                         framework="fastapi", package_manager="pip",
                         install_command="pip install -r requirements.txt", build_command=None,
                         test_command="pytest", start_command="uvicorn app:app",
                         entry_points=["app/main.py"], file_count=42, outline="app/ ...",
                         symbol_index_path="data/index/p1.json", database=db, baseline=baseline,
                         mode="full", created_at=NOW),
        s.Requirement(id="FR-1", text="Employees can request leave"),
        criterion,
        story,
        question,
        s.RequirementsSpec(problem="Leave by email",
                           functional=[s.Requirement(id="FR-1", text="x")],
                           non_functional=[s.Requirement(id="NFR-1", text="fast")],
                           stories=[story], criteria=[criterion], assumptions=["one approver"],
                           questions=[question]),
        _endpoint(),
        s.ModuleSpec(name="leave", files=["app/leave.py"], depends_on=[]),
        s.ArchitectureSpec(stack="fastapi+sqlite",
                           modules=[s.ModuleSpec(name="leave", files=[], depends_on=[])],
                           tables=[_table()], endpoints=[_endpoint()], file_layout=["app/"],
                           security_notes=["validate dates"]),
        s.TaskProfile(task_type="feature", complexity="medium", route="feature",
                      needs_requirements=True, needs_architecture=True,
                      agents=["classifier", "analyst"], parallel_groups=[["developer", "qa"]],
                      validation=["compile", "import"], classified_by="rules", confidence=0.9,
                      reasons=["mentions endpoint"]),
        task,
        s.ImplementationPlan(tasks=[task]),
        s.FileBlock(path="app/leave.py", content="x = 1\n"),
        s.EditBlock(path="app/leave.py", search="x = 1", replace="x = 2"),
        s.CodeChange(files=[s.FileBlock(path="a.py", content="")],
                     edits=[s.EditBlock(path="b.py", search="a", replace="b")],
                     handoff_note="added leave API"),
        failure,
        s.TestReport(passed=3, failed=1, errors=0, skipped=0, duration_s=2.0, failures=[failure],
                     level_reached="acceptance", criteria_coverage={"AC-1": "fail"},
                     isolation="docker", passed_ids=["tests/test_a.py::test_ok"]),
        issue,
        s.ReviewReport(issues=[issue]),
        message,
        s.LLMRequest(agent="developer", messages=[message], max_tokens=100, prompt_version="1",
                     run_id="r1", ticket_key="LM-6"),
        s.LLMResponse(content="ok", input_tokens=None, output_tokens=None, total_tokens=None,
                      token_source="unknown", model="m", latency_ms=5, finish_reason=None,
                      provider_meta={"raw": 1}),
        s.UsageRecord(id="u1", run_id="r1", ticket_key="LM-6", agent="developer", model="m",
                      attempt=1, input_tokens=10, output_tokens=None, token_source="estimated",
                      cost_usd=None, cost_source="unknown", latency_ms=5, cache_hit=False,
                      status="ok", error_type=None, created_at=NOW),
        s.Ticket(key="LM-6", project_id="p1", epic_key="LM-1", type="task", title="Leave API",
                 description="", status="in_progress", ledger_state="running", priority=1,
                 assignee="developer", criteria_ids=["AC-1"], attempts=0, tokens_in=0,
                 tokens_out=0, cost_usd=None, markers=["blocked"], created_at=NOW,
                 updated_at=NOW),
        s.TicketLink(from_key="LM-5", to_key="LM-6", kind="blocks"),
        s.Comment(id="c1", ticket_key="LM-6", author="qa", body="tests added", created_at=NOW),
        s.TicketEvent(id=1, project_id="p1", ticket_key="LM-6", kind="created", data={"a": [1]},
                      actor="orchestrator", created_at=NOW),
        s.Alert(id="a1", run_id="r1", ticket_key=None, kind="low_pass_rate", severity="P1",
                question="Deliver?", evidence="70%", options=["deliver", "retry"],
                default_option="deliver", deadline=NOW + timedelta(minutes=15), status="open",
                answer=None),
        s.Run(id="r1", project_id="p1", epic_key="LM-1", strategy="adaptive", preset="balanced",
              status="running", stop_reason=None, started_at=NOW, finished_at=None),
        s.Job(id="j1", kind="run_epic", payload={"run_id": "r1"}, status="queued", attempts=0,
              locked_by=None, created_at=NOW, updated_at=NOW),
        s.Delivery(run_id="r1", preview_url=None, zip_path=None, report_path="data/r1/report.md",
                   pass_rate=None, labels=["needs_review"], branch=None, pr_url=None),
    ]


@pytest.mark.parametrize("model", list(EXPECTED_FIELDS), ids=lambda m: m.__name__)
def test_ac_m00_02_exact_field_names(model: type[BaseModel]) -> None:
    assert set(model.model_fields) == EXPECTED_FIELDS[model]


@pytest.mark.parametrize("enum", list(EXPECTED_ENUMS), ids=lambda e: e.__name__)
def test_ac_m00_02_enum_values(enum) -> None:
    assert {member.value for member in enum} == EXPECTED_ENUMS[enum]


def test_ac_m00_02_every_model_has_a_sample() -> None:
    covered = {type(sample) for sample in samples()}
    assert set(EXPECTED_FIELDS) <= covered


@pytest.mark.parametrize("sample", samples(), ids=lambda m: type(m).__name__)
def test_ac_m00_02_json_round_trip(sample: BaseModel) -> None:
    model = type(sample)
    restored = model.model_validate_json(sample.model_dump_json())
    assert restored == sample


@pytest.mark.parametrize("model", list(EXPECTED_FIELDS), ids=lambda m: m.__name__)
def test_ac_m00_02_extra_fields_forbidden(model: type[BaseModel]) -> None:
    sample = next(x for x in samples() if type(x) is model)
    data = sample.model_dump(mode="json")
    data["unexpected_field"] = 1
    with pytest.raises(ValidationError):
        model.model_validate(data)


@pytest.mark.parametrize("path", ["../x.py", "/etc/passwd", "C:\\x.py"])
def test_file_block_rejects_unsafe_path(path: str) -> None:
    with pytest.raises(ValidationError):
        s.FileBlock(path=path, content="")


def test_project_key_validated() -> None:
    with pytest.raises(ValidationError):
        s.Project(id="p", key="lm", name="x", source=s.ProjectSource(kind="new"), created_at=NOW)


def test_naive_datetime_rejected() -> None:
    with pytest.raises(ValidationError):
        s.Comment(id="c", ticket_key="LM-1", author="u", body="b",
                  created_at=datetime(2026, 1, 1))


def test_github_source_needs_url() -> None:
    with pytest.raises(ValidationError):
        s.ProjectSource(kind="github")


def test_ac_m00_02_test_report_passed_ids_optional():
    """M03 contract request: `passed_ids` is optional; old reports without it validate."""
    old = {"passed": 1, "failed": 0, "errors": 0, "skipped": 0, "duration_s": 0.1,
           "failures": [], "level_reached": "acceptance", "criteria_coverage": {},
           "isolation": "docker"}
    assert s.TestReport.model_validate(old).passed_ids == []
