"""Seed a realistic demo board ("Leave management", LM-1 to LM-10) so the web app (M06)
can be built before the real flow exists.

    python scripts/seed_demo.py            seed FACTORY_DATA_DIR/factory.db (skips if seeded)
    python scripts/seed_demo.py --reset    remove the demo project first, then seed
    python scripts/seed_demo.py --db PATH  seed another database file
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from factory.schemas import (
    Alert,
    Project,
    ProjectSource,
    Run,
    Ticket,
    TicketLink,
    UsageRecord,
    utcnow,
)
from factory.storage.db import transaction
from factory.storage.migrate import open_database
from factory.storage.repos import AlertRepo, ProjectRepo, RunRepo, TicketRepo, UsageRepo

PROJECT_ID = "demo-leave"
RUN_ID = "demo-run-1"
ACTOR = "seed"

# key number, type, title, status, ledger, assignee, priority, markers, criteria
TICKETS: list[tuple[int, str, str, str, str | None, str, int, list[str], list[str]]] = [
    (1, "epic", "Leave management: request, approve and track leave", "in_progress", None,
     "user", 0, [], []),
    (2, "story", "Employees request leave and managers approve it", "resolved", None,
     "analyst", 1, [], ["AC-1", "AC-2", "AC-3"]),
    (3, "design", "API contract and data model for leave", "resolved", None,
     "architect", 1, [], []),
    (4, "task", "Leave request table and migration", "closed", "done",
     "developer", 2, [], ["AC-1"]),
    (5, "task", "POST /leave and GET /leave endpoints", "in_review", "task_check",
     "developer", 2, [], ["AC-1", "AC-2"]),
    (6, "task", "Approval workflow: approve and reject", "in_progress", "running",
     "developer", 3, [], ["AC-3"]),
    (7, "task", "Leave balance calculation", "todo", "ready",
     "developer", 4, [], ["AC-4"]),
    (8, "task", "Team leave calendar page", "todo", "pending",
     "developer", 5, ["blocked"], ["AC-5"]),
    (9, "bug", "Overlapping leave requests are accepted", "in_progress", "retry_queued",
     "developer", 2, [], ["AC-2"]),
    (10, "task", "Email managers when leave is requested", "todo", "parked",
     "developer", 6, ["parked", "escalated"], ["AC-6"]),
]

LINKS = [(4, 5, "blocks"), (5, 6, "blocks"), (6, 8, "blocks"), (7, 8, "blocks"),
         (9, 5, "caused_by"), (2, 3, "relates")]

COMMENTS = [
    (2, "analyst", "Assumed one approver per employee (recorded as an assumption)."),
    (3, "architect", "SQLite table leave_requests; endpoints POST/GET /leave, "
                     "POST /leave/{id}/approve and /reject."),
    (4, "orchestrator", "Merged after full test run: 12 passed."),
    (5, "qa", "Criteria tests for AC-1 and AC-2 written; contract tests generated."),
    (5, "reviewer", "Static checks clean; no blocking issues."),
    (6, "developer", "Handoff: approval endpoints added; rejection reason is required."),
    (9, "qa", "test_overlapping_leave_rejected fails: 201 returned, 409 expected."),
    (10, "orchestrator", "Parked after 2 fix attempts: SMTP settings unknown."),
]

# ticket, agent, input tokens, output tokens, token source, cost (None = unknown), cache hit
USAGE: list[tuple[int | None, str, int | None, int | None, str, float | None, bool]] = [
    (1, "classifier", None, None, "unknown", None, False),
    (2, "analyst", 1840, 1120, "provider", 0.0089, False),
    (3, "architect", 2210, 1630, "provider", 0.0121, False),
    (4, "developer", 1460, 980, "provider", 0.0074, False),
    (5, "developer", 1720, 1410, "estimated", None, False),
    (5, "qa", 1530, 1290, "provider", 0.0085, False),
    (6, "developer", 1900, 1500, "provider", 0.0102, False),
    (9, "developer", 640, 410, "provider", 0.0032, False),
    (4, "developer", 0, 0, "provider", None, True),
]


def _ago(base: datetime, minutes: int) -> datetime:
    return base - timedelta(minutes=minutes)


def seed(conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    """Create the demo project, run, tickets, links, comments, usage and one open alert."""
    now = now or utcnow()
    projects, tickets = ProjectRepo(conn), TicketRepo(conn)
    with transaction(conn, immediate=True):
        projects.create(Project(
            id=PROJECT_ID, key="LM", name="Leave management",
            source=ProjectSource(kind="new"), created_at=_ago(now, 120)))
        RunRepo(conn).create(Run(
            id=RUN_ID, project_id=PROJECT_ID, epic_key="LM-1", strategy="adaptive",
            preset="balanced", status="waiting_human", stop_reason=None,
            started_at=_ago(now, 90), finished_at=None))

        usage_by_ticket: dict[int, list[tuple]] = {}
        for row in USAGE:
            if row[0] is not None:
                usage_by_ticket.setdefault(row[0], []).append(row)

        for number, type_, title, status, ledger, assignee, priority, markers, criteria in TICKETS:
            key = tickets.next_key(PROJECT_ID)
            assert key == f"LM-{number}", key
            rows = [r for r in usage_by_ticket.get(number, []) if not r[6]]
            costs = [r[5] for r in rows]
            created = _ago(now, 100 - number * 5)
            tickets.create(Ticket(
                key=key, project_id=PROJECT_ID, epic_key=None if number == 1 else "LM-1",
                type=type_, title=title, description=f"{title}.", status=status,
                ledger_state=ledger, priority=priority, assignee=assignee,
                criteria_ids=criteria, attempts=2 if number == 10 else (1 if number == 9 else 0),
                tokens_in=sum(r[2] or 0 for r in rows), tokens_out=sum(r[3] or 0 for r in rows),
                cost_usd=None if not costs or None in costs else round(sum(costs), 6),
                markers=markers, created_at=created, updated_at=created + timedelta(minutes=2)),
                actor=ACTOR)

        for src, dst, kind in LINKS:
            tickets.link(TicketLink(from_key=f"LM-{src}", to_key=f"LM-{dst}", kind=kind),
                         actor=ACTOR)
        for number, author, body in COMMENTS:
            tickets.comment(f"LM-{number}", author, body)

        usage = UsageRepo(conn)
        for i, (number, agent, tin, tout, source, cost, hit) in enumerate(USAGE, start=1):
            usage.record(UsageRecord(
                id=f"demo-usage-{i}", run_id=RUN_ID,
                ticket_key=f"LM-{number}" if number else None, agent=agent,
                model="demo-cheap", attempt=1, input_tokens=tin, output_tokens=tout,
                token_source=source, cost_usd=cost,
                cost_source="configured_price" if cost is not None else "unknown",
                latency_ms=0 if hit else 900 + 37 * i, cache_hit=hit, status="ok",
                error_type=None, created_at=_ago(now, 80 - i * 5)))

        AlertRepo(conn).create(Alert(
            id="demo-alert-1", run_id=RUN_ID, ticket_key="LM-10", kind="high_impact_ambiguity",
            severity="P1",
            question="Should leave notification emails include the employee's stated reason "
                     "(may contain medical details)?",
            evidence="Story LM-2 says 'notify the manager with the request details'; "
                     "leave reasons can contain personal health data.",
            options=["exclude_reason", "include_reason"], default_option="exclude_reason",
            deadline=now + timedelta(minutes=15), status="open", answer=None))
    return {"project_id": PROJECT_ID, "run_id": RUN_ID, "tickets": len(TICKETS),
            "links": len(LINKS), "comments": len(COMMENTS), "usage_records": len(USAGE),
            "alerts": 1}


def reset(conn: sqlite3.Connection) -> None:
    """Remove the demo project and everything that hangs off it."""
    with transaction(conn, immediate=True):
        conn.execute("DELETE FROM usage_records WHERE run_id = ?", (RUN_ID,))
        conn.execute("DELETE FROM projects WHERE id = ?", (PROJECT_ID,))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, help="database file (default: FACTORY_DATA_DIR)")
    parser.add_argument("--reset", action="store_true", help="remove the demo project first")
    args = parser.parse_args(argv)
    conn = open_database(args.db)
    try:
        if args.reset:
            reset(conn)
        if ProjectRepo(conn).get(PROJECT_ID) is not None:
            print("demo project already seeded (use --reset to recreate it)")
            return 0
        summary = seed(conn)
        print("seeded: " + ", ".join(f"{k}={v}" for k, v in summary.items()))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
