"""`build_delivery(run_id, state, deps) -> Delivery`: the hand-off from M05's `deliver` node.

Idempotent: running it again for the same run overwrites the files and the row. Preview and
smoke failures are recorded in the report, never raised. The outward actions (branch push,
pull request, notification) never make the delivery fail either.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from factory.core.errors import FactoryError
from factory.core.paths import check_id
from factory.delivery import notify
from factory.delivery.collect import collect, get_model
from factory.delivery.deploy_files import present_deploy_files, write_deploy_files
from factory.delivery.errors import DeliveryError
from factory.delivery.labels import compute_labels, pass_rate
from factory.delivery.outgoing import check_changes, factory_changes
from factory.delivery.package import build_zip
from factory.delivery.preview import PreviewOutcome, start_preview
from factory.delivery.report import render_report
from factory.orchestration.deps import Deps
from factory.orchestration.workspaces import RunWorkspace
from factory.schemas.reports import ReviewReport, TestReport
from factory.schemas.runs import Delivery
from factory.schemas.specs import TaskProfile

log = logging.getLogger(__name__)
ACTOR = "delivery"


def delivery_dir(deps: Deps, run_id: str) -> Path:
    return deps.data_dir / "deliveries" / check_id(run_id, "run id")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))                      # LF line endings


def _epic_title(deps: Deps, state: dict[str, Any], run_id: str) -> str:
    key = state.get("epic_key", "")
    try:
        return f"{key}: {deps.tickets.get(key).title}" if key else run_id
    except FactoryError:
        return key or run_id


def event(deps: Deps, project_id: str, epic_key: str | None, kind: str, **data: Any) -> None:
    """A delivery event on the board's log. `data` never holds a secret or a value."""
    try:
        deps.events.append(project_id, epic_key, kind, data, ACTOR)
    except Exception:                                           # logging must not break a run
        log.warning("could not record %s", kind)


def build_delivery(run_id: str, state: dict[str, Any], deps: Deps) -> Delivery:
    run = deps.runs.get(run_id)
    project_id = (run.project_id if run else None) or state["project_id"]
    epic_key = (run.epic_key if run else None) or state.get("epic_key")
    state = {**state, "project_id": project_id, "epic_key": epic_key}
    profile = deps.projects.get_profile(project_id)
    ws = RunWorkspace(deps.workspaces_root, project_id, run_id)
    task_profile = get_model(state, "task_profile", TaskProfile)
    route = task_profile.route.value if task_profile else None
    report = get_model(state, "test_report", TestReport)
    review = get_model(state, "review", ReviewReport)
    plan = state.get("plan")
    code_produced = bool(plan is not None and plan.tasks) and ws.main.is_dir()
    is_new_app = route == "new_app" and code_produced

    deploy_files: list[str] = []
    if is_new_app:
        write_deploy_files(ws.main, _app_name(deps, project_id))
        deploy_files = present_deploy_files(ws.main)
    changes = factory_changes(ws) if code_produced else {}
    outgoing = check_changes(changes, ws.base, deps.policy.redaction) if changes else None
    blocked = bool(outgoing and outgoing.blocked)
    rate = state.get("pass_rate") if state.get("pass_rate") is not None else pass_rate(report)
    labels = [lb.value for lb in compute_labels(
        state, report=report, review=review, route=route, status=state.get("run_status"),
        outgoing_blocked=blocked)]

    preview = PreviewOutcome(note="not started: no runnable code was produced")
    if code_produced and route != "analysis_only" and (profile is None or
                                                       profile.mode.value != "analysis_only"):
        architecture = state.get("architecture")
        endpoints = architecture.endpoints if architecture is not None else []
        if profile is None:
            preview = PreviewOutcome(note="not started: the project has no profile")
        else:
            preview = start_preview(deps, run_id, ws.main, profile, endpoints)
        if preview.url is None:
            event(deps, project_id, epic_key, "delivery.preview_failed", run_id=run_id,
                  reason=preview.note)
    elif route == "analysis_only" or (profile and profile.mode.value == "analysis_only"):
        preview = PreviewOutcome(note="analysis-only run: nothing to run")

    started = run.started_at if run else None
    data = collect(run_id, state, deps, labels=labels, pass_rate=rate,
                   status=state.get("run_status") or (run.status.value if run else "unknown"),
                   title=_epic_title(deps, state, run_id), profile=profile, ws=ws,
                   changes=changes, outgoing=outgoing, started=started,
                   preview_url=preview.url, preview_expires=preview.expires_at,
                   preview_note=preview.note, deploy_files=deploy_files,
                   is_new_app=is_new_app)
    markdown, html = render_report(data)
    folder = delivery_dir(deps, run_id)
    write_text(folder / "report.md", markdown)
    write_text(folder / "report.html", html)
    zip_path = None
    if code_produced:
        zip_path = build_zip(ws.main, folder / "project.zip", report_markdown=markdown,
                             replacements=outgoing.sanitized if outgoing else None)
    if blocked:
        event(deps, project_id, epic_key, "delivery.blocked", run_id=run_id,
              count=len(outgoing.introduced),
              findings=[{"kind": f.kind.value, "path": f.path, "line": f.line}
                        for f in outgoing.introduced])

    delivery = Delivery(run_id=run_id, preview_url=preview.url,
                        zip_path=str(zip_path) if zip_path else None,
                        report_path=str(folder / "report.md"), pass_rate=rate,
                        labels=labels, branch=None, pr_url=None)
    deps.deliveries.save(delivery)
    delivery = _auto_pr(deps, state, delivery)
    event(deps, project_id, epic_key, "delivery.built", run_id=run_id, labels=labels,
          pass_rate=rate, zip=bool(zip_path), preview=bool(preview.url))
    notify.notify_delivery(deps, delivery, title=data.title)
    return delivery


def _app_name(deps: Deps, project_id: str) -> str:
    project = deps.projects.get(project_id)
    return project.name if project else "App"


def _auto_pr(deps: Deps, state: dict[str, Any], delivery: Delivery) -> Delivery:
    """Push a branch and open a draft-or-ready PR when the flag and the run's `auto_pr`
    option are both on. Any failure is recorded and the delivery stands."""
    if not (deps.policy.features.github_pr and state.get("auto_pr")):
        return delivery
    from factory.delivery.actions import push_branch_for_run

    project = deps.projects.get(state["project_id"])
    if project is None or project.source.kind.value != "github":
        return delivery
    try:
        return push_branch_for_run(deps, delivery.run_id, open_pr=True)
    except DeliveryError as exc:
        log.warning("automatic branch push stopped: %s", exc)
        return deps.deliveries.get(delivery.run_id) or delivery


__all__ = ["build_delivery", "delivery_dir", "event", "write_text"]
