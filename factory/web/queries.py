"""Small read-only queries the repositories do not offer."""

from __future__ import annotations

import sqlite3

from factory.storage.db import from_json


def redaction_counts(conn: sqlite3.Connection, project_id: str,
                     run_id: str | None = None) -> dict[str, int]:
    """Secrets masked so far, per kind, from `redaction` events. Events carry only the
    kind and the placeholder, never a value."""
    counts: dict[str, int] = {}
    rows = conn.execute("SELECT data FROM ticket_events WHERE project_id = ? AND kind = "
                        "'redaction' ORDER BY id", (project_id,)).fetchall()
    for row in rows:
        data = from_json(row["data"], {})
        if run_id is not None and data.get("run_id") not in (None, run_id):
            continue
        kind = str(data.get("kind", "unknown"))
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def reduced_isolation(conn: sqlite3.Connection, project_id: str,
                      run_id: str | None = None) -> bool:
    """True when any event of the run reports subprocess isolation (no Docker)."""
    rows = conn.execute("SELECT data FROM ticket_events WHERE project_id = ? AND "
                        "data LIKE '%subprocess%'", (project_id,)).fetchall()
    for row in rows:
        data = from_json(row["data"], {})
        if data.get("isolation") == "subprocess" and run_id in (None, data.get("run_id")):
            return True
    return False
