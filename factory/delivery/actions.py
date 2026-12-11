"""The two opt-in outward actions, run for a finished run: push a branch (and open a pull
request) and write back to the local folder. Both check the flag, re-run the outgoing
secret check on the factory's diff, and record what they did in the run's events.
"""

from __future__ import annotations

import logging
from pathlib import Path

from factory.core.errors import FactoryError
from factory.delivery import github
from factory.delivery.build import ACTOR, event
from factory.delivery.errors import DeliveryError, OutgoingBlocked, WritebackRefused
from factory.delivery.gitcmd import auth_env
from factory.delivery.outgoing import OutgoingCheck, check_changes, factory_changes
from factory.delivery.report import summary_markdown
from factory.delivery.writeback import write_back
from factory.orchestration.deps import Deps
from factory.orchestration.workspaces import RunWorkspace
from factory.schemas.project import Project
from factory.schemas.runs import Delivery, DeliveryLabel, Run

log = logging.getLogger(__name__)


def _load(deps: Deps, run_id: str) -> tuple[Run, Project, Delivery]:
    run = deps.runs.get(run_id)
    delivery = deps.deliveries.get(run_id)
    project = deps.projects.get(run.project_id) if run else None
    if run is None or project is None or delivery is None:
        raise DeliveryError("the run has no delivery yet")
    return run, project, delivery


def _checked_changes(deps: Deps, run: Run, delivery: Delivery, action: str
                     ) -> tuple[RunWorkspace, dict[str, str | None]]:
    """The factory's changes, after the outgoing secret check. A secret the factory
    introduced blocks the action, adds `unsafe` and is recorded (kind and place only)."""
    ws = RunWorkspace(deps.workspaces_root, run.project_id, run.id)
    changes = factory_changes(ws)
    check: OutgoingCheck = check_changes(changes, ws.base, deps.policy.redaction)
    if check.blocked:
        labels = sorted({*delivery.labels, DeliveryLabel.unsafe}, key=lambda lb: lb.value)
        deps.deliveries.save(delivery.model_copy(update={"labels": labels}))
        event(deps, run.project_id, run.epic_key, "delivery.blocked", run_id=run.id,
              action=action, count=len(check.introduced),
              findings=[{"kind": f.kind.value, "path": f.path, "line": f.line}
                        for f in check.introduced])
        raise OutgoingBlocked(len(check.introduced))
    if not changes:
        raise DeliveryError("the run changed no files")
    return ws, changes


def _epic_title(deps: Deps, run: Run) -> str:
    try:
        return deps.tickets.get(run.epic_key).title
    except FactoryError:
        return run.epic_key


def _pr_body(delivery: Delivery) -> str:
    path = Path(delivery.report_path)
    summary = summary_markdown(path.read_text(encoding="utf-8")) if path.is_file() else ""
    labels = ", ".join(lb.value for lb in delivery.labels)
    note = (f"\n**Labels:** {labels}. This is a draft: review before merging.\n"
            if labels else "")
    return f"{summary}{note}\n_Opened by the AI Software Factory. Nothing was merged._\n"


def push_branch_for_run(deps: Deps, run_id: str, *, open_pr: bool,
                        cfg: github.GithubConfig | None = None) -> Delivery:
    """Push `factory/<epic>` to the project's GitHub repository and optionally open a pull
    request (a draft when the delivery has any label). Stores `branch` and `pr_url`."""
    if not deps.policy.features.github_pr:
        raise DeliveryError("pushing a branch is turned off (features.github_pr)")
    run, project, delivery = _load(deps, run_id)
    source = project.source
    if source.kind.value != "github" or not source.url:
        raise DeliveryError("only projects imported from GitHub can push a branch")
    cfg = cfg or github.config_from_settings()
    owner_repo = cfg.repo or (github.parse_repo(source.url, cfg.enterprise_host)
                              if open_pr else None)
    if delivery.branch and (delivery.pr_url or not open_pr):
        return delivery                                       # already done
    ws, changes = _checked_changes(deps, run, delivery, "push_branch")
    title = _epic_title(deps, run)
    branch = delivery.branch
    try:
        if branch is None:
            git_dir = ws.base / ".git"
            if not git_dir.is_dir():
                raise DeliveryError("the project copy has no git history to branch from")
            published = github.publish_branch(git_dir, source.url, changes,
                                              epic_key=run.epic_key, epic_title=title,
                                              cfg=cfg)
            branch = published.branch
            delivery = delivery.model_copy(update={"branch": branch})
            deps.deliveries.save(delivery)
            event(deps, run.project_id, run.epic_key, "delivery.branch_pushed", run_id=run_id,
                  branch=branch, files=len(changes))
        if open_pr and owner_repo is not None:
            base = github.default_branch(
                source.url, auth_env(source.url, cfg.token, cfg.enterprise_host),
                cfg.secrets, fallback=source.branch)
            url = github.open_pull_request(
                cfg, *owner_repo, head=branch, base=source.branch or base,
                title=f"{run.epic_key}: {title}", body=_pr_body(delivery),
                draft=bool(delivery.labels))
            delivery = delivery.model_copy(update={"pr_url": url})
            deps.deliveries.save(delivery)
            event(deps, run.project_id, run.epic_key, "delivery.pr_opened", run_id=run_id,
                  branch=branch, draft=bool(delivery.labels))
    except DeliveryError as exc:
        event(deps, run.project_id, run.epic_key, "delivery.action_failed", run_id=run_id,
              action="push_branch", reason=str(exc))
        raise
    return delivery


def write_back_for_run(deps: Deps, run_id: str, *, confirm: bool) -> dict:
    """Write the run's changes back to the original local folder (flag
    `features.local_writeback`, explicit confirmation). Returns what was done."""
    if not deps.policy.features.local_writeback:
        raise WritebackRefused("write-back is turned off (features.local_writeback)")
    if not confirm:
        raise WritebackRefused("write-back needs an explicit confirmation")
    run, project, delivery = _load(deps, run_id)
    try:
        _ws, changes = _checked_changes(deps, run, delivery, "write_back")
        result = write_back(project, run, changes, deps)
    except DeliveryError as exc:
        event(deps, run.project_id, run.epic_key, "delivery.action_failed", run_id=run_id,
              action="write_back", reason=str(exc))
        raise
    event(deps, run.project_id, run.epic_key, "delivery.write_back", run_id=run_id, **result)
    return result


__all__ = ["ACTOR", "push_branch_for_run", "write_back_for_run"]
