"""Write actions of the web app. They only create rows the spec lets the web app create
(projects, epic tickets, runs) and enqueue jobs; the worker does everything else.

Free text goes through `factory.core.redaction` before it is stored; the raw text is
never written to the database, the event log or the logs.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from factory.core.errors import ContractError
from factory.core.ids import is_project_key, new_id, suggest_project_key
from factory.core.paths import is_allowed_source
from factory.schemas.common import utcnow
from factory.schemas.project import Project, ProjectSource
from factory.schemas.runs import JobKind
from factory.storage.db import transaction
from factory.web.deps import Ctx

GITHUB_RE = re.compile(r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?(?:\.git)?/?$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
SOURCE_KINDS = ("github", "local", "new")


def valid_branch(name: str) -> bool:
    return bool(BRANCH_RE.match(name)) and ".." not in name and not name.endswith(("/", ".lock"))


def add_project(ctx: Ctx, data: Mapping[str, str | None]) -> tuple[Project | None, dict[str, str]]:
    """Validate the Add project form, create the project and enqueue its `onboard` job.
    Returns the project, or None with `{field: message}` errors."""
    get = lambda name: (data.get(name) or "").strip()  # noqa: E731
    errors: dict[str, str] = {}
    name, kind = get("name"), get("source_kind") or "new"
    if not name:
        errors["name"] = "Give the project a name."
    elif len(name) > 80:
        errors["name"] = "The name can be at most 80 characters."
    key = get("key").upper() or (suggest_project_key(name) if name else "")
    if key and not is_project_key(key):
        errors["key"] = "The key is 2 to 5 capital letters (for example LM)."
    elif key and ctx.projects.get_by_key(key) is not None:
        errors["key"] = f"The key {key} is already used by another project."
    url = branch = path = None
    if kind not in SOURCE_KINDS:
        errors["source_kind"] = "Choose GitHub, local folder or new project."
    elif kind == "github":
        url, branch = get("url"), get("branch") or None
        if not GITHUB_RE.match(url):
            errors["url"] = "Enter a GitHub repository URL such as https://github.com/owner/repo."
        if branch is not None and not valid_branch(branch):
            errors["branch"] = "That is not a valid branch name."
    elif kind == "local":
        path = get("path")
        if not path:
            errors["path"] = "Enter the folder to copy."
        elif not _allowed_local(ctx, path):
            errors["path"] = ("This folder is outside the allowed roots (FACTORY_ALLOWED_ROOTS) "
                              "or does not exist.")
    if errors:
        return None, errors
    project = Project(id=new_id(), key=key, name=name, created_at=utcnow(),
                      source=ProjectSource(kind=kind, url=url, branch=branch, path=path))
    try:
        with transaction(ctx.conn, immediate=True):
            ctx.projects.create(project)
            ctx.jobs.enqueue(JobKind.onboard, {"project_id": project.id})
    except ContractError:
        return None, {"key": f"The key {key} is already used by another project."}
    return project, {}


def _allowed_local(ctx: Ctx, path: str) -> bool:
    try:
        return is_allowed_source(Path(path), ctx.settings.allowed_roots)
    except (OSError, ValueError):
        return False
