"""Gather everything the report needs from the final state, the database and the workspace.

Nothing here holds a secret value: findings carry kind, path and line only.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any

from factory.delivery.data import (
    ChangedFile,
    CriterionRow,
    Metrics,
    ParkedTask,
    RepoFinding,
    ReportData,
    Sensitive,
)
from factory.delivery.outgoing import OutgoingCheck, added_lines
from factory.orchestration.deps import Deps
from factory.orchestration.workspaces import RunWorkspace, read_file
from factory.sandbox.coverage import criteria_in
from factory.schemas.project import ProjectProfile
from factory.schemas.reports import TestReport
from factory.schemas.specs import ArchitectureSpec, RequirementsSpec, TaskProfile
from factory.storage.db import from_json


def get_model(state: dict[str, Any], key: str, kind: type):
    """A model field of the state, accepting a plain dict from an older checkpoint."""
    value = state.get(key)
    return value if value is None or isinstance(value, kind) else kind.model_validate(value)


def diff_stats(before: str | None, after: str | None) -> tuple[str, int, int]:
    """(status, added lines, removed lines) of one file."""
    if after is None:
        return "deleted", 0, len((before or "").splitlines())
    if before is None:
        return "added", len(after.splitlines()), 0
    old, new = before.splitlines(), after.splitlines()
    removed = sum(i2 - i1 for tag, i1, i2, _j1, _j2 in
                  SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
                  if tag in ("replace", "delete"))
    return "modified", len(added_lines(before, after)), removed


def changed_files(ws: RunWorkspace, changes: dict[str, str | None]) -> list[ChangedFile]:
    rows = []
    for path, after in sorted(changes.items()):
        status, added, removed = diff_stats(read_file(ws.base, path), after)
        rows.append(ChangedFile(path, status, added, removed))
    return rows


def criteria_rows(requirements: RequirementsSpec | None,
                  report: TestReport | None) -> list[CriterionRow]:
    coverage = dict(report.criteria_coverage) if report else {}
    tests: dict[str, list[str]] = {}
    if report:
        for test_id in [*report.passed_ids, *(f.test_id for f in report.failures)]:
            for criterion in criteria_in(test_id):
                if test_id not in tests.setdefault(criterion, []):
                    tests[criterion].append(test_id)
    rows, seen = [], set()
    for c in requirements.criteria if requirements else []:
        seen.add(c.id)
        rows.append(CriterionRow(c.id, f"Given {c.given}, when {c.when}, then {c.then}",
                                 tests.get(c.id, []), coverage.get(c.id, "untested")))
    rows += [CriterionRow(cid, "", tests.get(cid, []), result)
             for cid, result in sorted(coverage.items()) if cid not in seen]
    return rows


def parked_tasks(state: dict[str, Any]) -> list[ParkedTask]:
    plan = state.get("plan")
    titles = {t.id: t.title for t in plan.tasks} if plan else {}
    return [ParkedTask(tid, titles.get(tid, ""), str(r.get("reason") or "no reason recorded"))
            for tid, r in sorted((state.get("task_results") or {}).items())
            if isinstance(r, dict) and r.get("status") == "parked"]


def metrics(run_id: str, state: dict[str, Any], deps: Deps, started: datetime | None
            ) -> Metrics:
    records = deps.usage.for_run(run_id)
    totals = deps.usage.totals(records) if records else {}
    retries = 0
    epic = state.get("epic_key")
    if epic and state.get("project_id"):
        retries = sum(t.attempts for t in deps.tickets.of_epic(state["project_id"], epic))
    seconds = (deps.clock() - started).total_seconds() if started else None
    return Metrics(
        calls=totals.get("calls", 0), cache_hits=totals.get("cache_hits", 0),
        errors=totals.get("errors", 0),
        input_tokens=totals.get("input_tokens"), output_tokens=totals.get("output_tokens"),
        token_sources=list(totals.get("token_sources", [])),
        cost_usd=totals.get("cost_usd"), unknown_cost_calls=totals.get("unknown_cost_calls", 0),
        seconds=seconds, retries=retries,
        agents_run=sorted({r.agent.value for r in records}),
        agents_skipped=sorted(str(getattr(a, "value", a))
                              for a in state.get("skipped_agents") or []))


def request_redactions(deps: Deps, project_id: str, run_id: str) -> dict[str, int]:
    """Secrets masked in the user's request, per kind, from `redaction` events."""
    counts: Counter[str] = Counter()
    rows = deps.conn.execute("SELECT data FROM ticket_events WHERE project_id = ? AND "
                             "kind = 'redaction' ORDER BY id", (project_id,)).fetchall()
    for row in rows:
        data = from_json(row["data"], {})
        if data.get("location") == "request" and data.get("run_id") in (None, run_id):
            counts[str(data.get("kind", "unknown"))] += 1
    return dict(sorted(counts.items()))


def sensitive(deps: Deps, project_id: str, run_id: str, profile: ProjectProfile | None,
              outgoing: OutgoingCheck | None) -> Sensitive:
    findings = list(profile.secret_findings) if profile else []
    return Sensitive(
        request_counts=request_redactions(deps, project_id, run_id),
        repository_counts=dict(sorted(Counter(f.kind.value for f in findings).items())),
        repository_findings=[RepoFinding(f.kind.value, f.path or "", f.line) for f in findings],
        introduced=[RepoFinding(f.kind.value, f.path or "", f.line)
                    for f in (outgoing.introduced if outgoing else [])])


def collect(run_id: str, state: dict[str, Any], deps: Deps, *, labels: list[str],
            pass_rate: float | None, status: str, title: str, profile: ProjectProfile | None,
            ws: RunWorkspace, changes: dict[str, str | None], outgoing: OutgoingCheck | None,
            started: datetime | None, preview_url: str | None, preview_expires: datetime | None,
            preview_note: str | None, deploy_files: list[str], is_new_app: bool) -> ReportData:
    report = get_model(state, "test_report", TestReport)
    requirements = get_model(state, "requirements", RequirementsSpec)
    task_profile = get_model(state, "task_profile", TaskProfile)
    return ReportData(
        run_id=run_id, title=title, request=state.get("request", ""),
        route=task_profile.route.value if task_profile else "unknown", status=status,
        labels=labels, pass_rate=pass_rate, stop_reason=state.get("stop_reason"),
        preview_url=preview_url, preview_expires=preview_expires, preview_note=preview_note,
        isolation=report.isolation if report else None,
        criteria=criteria_rows(requirements, report),
        assumptions=list(requirements.assumptions) if requirements else [],
        architecture=get_model(state, "architecture", ArchitectureSpec),
        changed=changed_files(ws, changes), parked=parked_tasks(state),
        metrics=metrics(run_id, state, deps, started),
        sensitive=sensitive(deps, state.get("project_id", ""), run_id, profile, outgoing),
        deploy_files=deploy_files, is_new_app=is_new_app)


__all__ = ["changed_files", "collect", "criteria_rows", "diff_stats", "get_model", "metrics",
           "parked_tasks", "request_redactions", "sensitive"]
