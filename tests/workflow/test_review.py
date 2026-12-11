"""T05-11: the review node and blocking-issue handling."""

from __future__ import annotations

from factory.orchestration.fakes import mock_deps
from factory.schemas.reports import ReviewIssue
from factory.schemas.runs import RunStatus
from factory.schemas.tickets import LedgerState, TicketMarker, TicketStatus, TicketType
from tests.workflow.conftest import TODO_REQUEST, edit, run_request, scripted_fixtures

ROUTER = "app/routers/todos.py"
ANCHOR = 'router = APIRouter(tags=["todos"])'


def flagging_scan(*, until_fixed: bool):
    """A safety scan that flags the router in `main/` (the review), not in task checks."""
    def scan(workspace, language, changed):
        if workspace.name != "main" or ROUTER not in changed:
            return []
        text = (workspace / ROUTER).read_text(encoding="utf-8")
        if until_fixed and "# reviewed" in text:
            return []
        return [ReviewIssue(severity="blocking", category="py_shell", file=ROUTER, line=3,
                            message="runs a shell command", source="static")]
    return scan


def _deps(tmp_path, *, until_fixed: bool):
    fixtures = scripted_fixtures(tmp_path, {"developer": [
        (f"review:py_shell:{ROUTER}", edit(ROUTER, ANCHOR, ANCHOR + "\n# reviewed",
                                           "removed the shell call"))]})
    return mock_deps(tmp_path / "run", fixtures_dir=fixtures,
                     safety_scan=flagging_scan(until_fixed=until_fixed))


async def test_review_passes_and_resolves_design_tickets(deps):
    run, outcome = await run_request(deps, TODO_REQUEST)
    assert outcome.status == RunStatus.done
    review = outcome.values["review"]
    assert [i for i in review.issues if i.severity == "blocking"] == []
    assert not any(r.agent == "reviewer" for r in deps.gateway.requests)   # no LLM review
    designs = deps.tickets.of_epic(run.project_id, run.epic_key, TicketType.design)
    assert designs and all(d.status == TicketStatus.closed for d in designs)


async def test_blocking_issue_goes_back_to_its_task_once(tmp_path):
    deps = _deps(tmp_path, until_fixed=True)
    try:
        _run, outcome = await run_request(deps, TODO_REQUEST)
        assert outcome.status == RunStatus.done
        fixes = [r for r in deps.gateway.requests if r.prompt_version.startswith("developer_fix")]
        assert len(fixes) == 1 and f"review:py_shell:{ROUTER}" in fixes[0].messages[-1].content
        t2 = next(t for t in outcome.values["plan"].tasks if t.id == "T2")
        ticket = deps.tickets.get(t2.ticket_key)
        assert ticket.status == TicketStatus.closed and ticket.attempts == 1
        assert "unsafe" not in outcome.values["labels"]
    finally:
        deps.conn.close()


async def test_unfixable_security_issue_delivers_unsafe(tmp_path):
    deps = _deps(tmp_path, until_fixed=False)
    try:
        run, outcome = await run_request(deps, TODO_REQUEST)
        assert outcome.status == RunStatus.done
        assert "unsafe" in outcome.values["labels"]
        t2 = next(t for t in outcome.values["plan"].tasks if t.id == "T2")
        ticket = deps.tickets.get(t2.ticket_key)
        assert TicketMarker.unsafe in ticket.markers
        assert ticket.ledger_state == LedgerState.done               # merged code kept
        assert "merged code kept" in deps.tickets.repo.comments(ticket.key)[-1].body
        assert "unsafe" in deps.deliveries.get(run.id).labels
        assert any("unresolved blocking review issue" in e for e in outcome.values["errors"])
    finally:
        deps.conn.close()
