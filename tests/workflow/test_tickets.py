"""T05-02: the ticket service, its templates and transition rules (AC-M05-05)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from factory.agents.types import BugDraft
from factory.core.errors import ContractError
from factory.core.interfaces import TicketWriter
from factory.orchestration.fakes import REPO_ROOT
from factory.orchestration.tickets import TicketService, allowed, design_sections
from factory.schemas.common import utcnow
from factory.schemas.plan import DevTask
from factory.schemas.project import Project, ProjectSource
from factory.schemas.tickets import LedgerState, TicketLink, TicketMarker, TicketStatus
from factory.storage.repos import EventLog, ProjectRepo
from tests.unit.m04.samples import todo_architecture, todo_requirements

S = TicketStatus


@pytest.fixture
def svc(deps):
    ProjectRepo(deps.conn).create(Project(id="p1", key="LM", name="Leave",
                                          source=ProjectSource(kind="new", url=None,
                                                               branch=None, path=None),
                                          created_at=utcnow()))
    return deps.tickets


def _task(**changes) -> DevTask:
    data = dict(id="T1", title="Models", kind="migration", files=["app/models.py"],
                interfaces=[], depends_on=[], criteria_ids=["AC-1"], ticket_key=None)
    data.update(changes)
    return DevTask(**data)


def _events(svc: TicketService, key: str) -> list:
    return EventLog(svc.conn).for_ticket(key)


def test_service_implements_ticket_writer(svc):
    assert isinstance(svc, TicketWriter)


def test_ac_m05_05_transition_table():
    legal = {(S.todo, S.in_progress), (S.in_progress, S.in_review),
             (S.in_review, S.resolved), (S.in_review, S.in_progress),
             (S.resolved, S.closed), (S.in_progress, S.todo), (S.in_review, S.todo),
             (S.resolved, S.todo)}
    for a in S:
        for b in S:
            assert allowed(a, b) == ((a, b) in legal), (a, b)


def test_ac_m05_05_illegal_moves_raise_and_legal_moves_emit_one_event(svc):
    epic = svc.create_epic("p1", "To-do app", "Build a to-do app")
    task = svc.create_task("p1", epic.key, _task())
    with pytest.raises(ContractError):
        svc.move(task.key, S.resolved, "skip review")
    with pytest.raises(ContractError):
        svc.move(task.key, S.closed, "skip everything")
    with pytest.raises(ContractError):
        svc.move(task.key, S.todo, "already todo")
    before = len(_events(svc, task.key))
    for status in (S.in_progress, S.in_review, S.in_progress, S.in_review, S.resolved,
                   S.closed):
        svc.move(task.key, status, "test")
    moves = [e for e in _events(svc, task.key)[before:] if e.kind == "status_changed"]
    assert len(moves) == 6 == len(_events(svc, task.key)) - before
    assert svc.get(task.key).status == S.closed
    with pytest.raises(ContractError):
        svc.move(task.key, S.todo, "closed is not open")


def test_reopen_from_any_open_status(svc):
    epic = svc.create_epic("p1", "E", "r")
    task = svc.create_task("p1", epic.key, _task())
    svc.walk(task.key, S.resolved, "merged")
    svc.move(task.key, S.todo, "bisect reopens it")
    assert svc.get(task.key).status == S.todo


def test_walk_steps_through_the_chain_one_event_each(svc):
    epic = svc.create_epic("p1", "E", "r")
    before = len(_events(svc, epic.key))
    svc.walk(epic.key, S.closed, "delivered")
    assert [e.data["to"] for e in _events(svc, epic.key)[before:]] == [
        "in_progress", "in_review", "resolved", "closed"]
    svc.walk(epic.key, S.resolved, "no-op")          # already past
    assert len(_events(svc, epic.key)) == before + 4


def test_templates_and_idempotent_creation(svc):
    req, arch = todo_requirements(), todo_architecture()
    epic = svc.create_epic("p1", "To-do app", "Build a to-do app")
    story = svc.create_story("p1", epic.key, req.stories[0], req.criteria)
    assert story.type == "story" and story.criteria_ids == ["AC-1", "AC-2"]
    assert "AC-1: Given no to-dos" in story.description and story.assignee == "analyst"
    designs = svc.create_designs("p1", epic.key, arch)
    assert [d.title for d in designs] == [t for t, _ in design_sections(arch)]
    assert "GET /todos" in designs[-1].description
    task = svc.create_task("p1", epic.key, _task(depends_on=["T0"]))
    assert (task.ledger_state, task.assignee) == (LedgerState.pending, "developer")
    assert task.title == "T1: Models" and "Depends on: T0" in task.description
    bug = svc.create_bug("p1", epic.key, BugDraft(
        title="tests/test_x.py::test_ac_1 fails", description="boom", fingerprint="f" * 40,
        criteria_ids=["AC-1"], suspected_task_id="T1"))
    assert bug.type == "bug" and bug.epic_key == epic.key
    # Nodes may run again after a restart: the same template gives the same ticket.
    assert svc.create_task("p1", epic.key, _task(depends_on=["T0"])).key == task.key
    assert svc.create_story("p1", epic.key, req.stories[0], req.criteria).key == story.key
    # story, designs, task, bug (the epic itself has no epic key)
    assert len(svc.of_epic("p1", epic.key)) == 1 + len(designs) + 1 + 1


def test_claim_is_atomic(svc):
    epic = svc.create_epic("p1", "E", "r")
    task = svc.create_task("p1", epic.key, _task())
    assert not svc.claim(task.key)                     # pending is not claimable
    svc.set_ledger(task.key, LedgerState.ready)
    assert svc.claim(task.key) is True
    assert svc.claim(task.key) is False                # a second claim fails
    assert svc.get(task.key).ledger_state == LedgerState.running


def test_markers_comments_links(svc):
    epic = svc.create_epic("p1", "E", "r")
    a = svc.create_task("p1", epic.key, _task())
    b = svc.create_task("p1", epic.key, _task(id="T2", title="Router"))
    svc.link(TicketLink(from_key=a.key, to_key=b.key, kind="blocks"))
    svc.mark(b.key, TicketMarker.parked)
    svc.mark(b.key, TicketMarker.parked)               # idempotent: no second event
    svc.comment(a.key, "developer", "handoff: models in app/models.py")
    kinds = [e.kind for e in _events(svc, b.key)]
    assert kinds.count("marker_changed") == 1
    assert svc.get(b.key).markers == [TicketMarker.parked]
    assert svc.repo.blockers(b.key) == [a.key]
    assert svc.repo.comments(a.key)[0].author == "developer"


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names |= {f"{node.module}.{a.name}" for a in node.names}
        elif isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
    return names


def test_ac_m05_05_no_agent_code_path_writes_tickets():
    factory = REPO_ROOT / "factory"
    for path in (factory / "agents").rglob("*.py"):
        found = {n for n in _imports(path)
                 if "tickets" in n or "orchestration" in n or "storage" in n}
        assert not found, f"{path} imports {found}"
    # Inside orchestration only the ticket service touches the ticket repository.
    for path in (factory / "orchestration").rglob("*.py"):
        if path.name == "tickets.py":
            continue
        found = {n for n in _imports(path) if n.startswith("factory.storage.repos.tickets")
                 or n.endswith(".TicketRepo")}
        assert not found, f"{path} writes tickets directly: {found}"
