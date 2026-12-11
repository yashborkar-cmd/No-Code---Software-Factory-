"""`onboard()`: turn a project source into `workspaces/<id>/base/` and a cached
`ProjectProfile`. No LLM calls.

Run by the worker for a `JobKind.onboard` job and by the orchestrator when the cached
profile is stale. Progress goes to the event log as `onboarding_step` events so the
board can show "Cloning", "Analysing code", and so on.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from factory.core.interfaces import SandboxClient
from factory.core.paths import workspace_dir
from factory.core.policy import Policy, load_policy
from factory.onboarding import sources
from factory.onboarding.baseline import run_baseline
from factory.onboarding.database import analyse_database
from factory.onboarding.detect import detect
from factory.onboarding.fingerprint import content_hash, fingerprint
from factory.onboarding.index import build_index, index_path, save_index
from factory.onboarding.outline import build_outline
from factory.onboarding.secrets_scan import counts, scan_workspace
from factory.onboarding.sources import SourceRefused
from factory.sandbox.profiles import LanguageRegistry
from factory.schemas.common import utcnow
from factory.schemas.project import Project, ProjectProfile, SourceKind
from factory.storage.repos.events import EventLog
from factory.storage.repos.projects import ProjectRepo

log = logging.getLogger(__name__)

ACTOR = "onboarding"
STEP_EVENT = "onboarding_step"
SECRETS_EVENT = "onboarding.secrets_found"
REFUSED_EVENT = "onboarding_refused"
FAILED_EVENT = "onboarding_failed"

LABELS = {
    "fetch_github": "Cloning", "fetch_local": "Copying", "fetch_new": "Creating from template",
    "cached": "Using cached analysis", "secrets": "Scanning for secrets",
    "detect": "Detecting language", "index": "Analysing code",
    "database": "Analysing database", "outline": "Summarising", "baseline":
        "Running baseline tests", "done": "Ready",
}


@dataclass
class _Fetched:
    fingerprint: str
    file_count: int = 0
    cached: bool = False      # the stored profile for this fingerprint still holds


class Onboarder:
    """Holds the dependencies of `onboard()`; each defaults to the process settings."""

    def __init__(self, conn: sqlite3.Connection, *, sandbox: SandboxClient | None = None,
                 policy: Policy | None = None, registry: LanguageRegistry | None = None,
                 workspaces_root: Path | None = None,
                 allowed_roots: list[Path] | None = None) -> None:
        from factory.core.settings import get_settings

        settings = get_settings()
        self.conn = conn
        self.policy = policy or load_policy(settings.factory_config_dir / "policy.yaml")
        self.registry = registry or LanguageRegistry(settings.factory_config_dir,
                                                     self.policy.features)
        self.workspaces_root = Path(workspaces_root or settings.factory_workspaces_dir)
        self.allowed_roots = allowed_roots
        self._sandbox = sandbox
        self.events = EventLog(conn)
        self.projects = ProjectRepo(conn)

    @property
    def sandbox(self) -> SandboxClient:
        if self._sandbox is None:
            from factory.sandbox.local import LocalSandbox

            self._sandbox = LocalSandbox(policy=self.policy)
        return self._sandbox

    def _step(self, project: Project, step: str, **data: object) -> None:
        self.events.append(project.id, None, STEP_EVENT,
                           {"step": step, "label": LABELS.get(step, step), **data}, ACTOR)

    def onboard(self, project: Project, *, force: bool = False) -> ProjectProfile:
        try:
            return self._onboard(project, force)
        except SourceRefused as exc:
            self.events.append(project.id, None, REFUSED_EVENT,
                               {"reason": exc.reason, "detail": exc.detail}, ACTOR)
            raise
        except Exception as exc:
            self.events.append(project.id, None, FAILED_EVENT,
                               {"error": type(exc).__name__}, ACTOR)
            raise

    # ---- steps ---------------------------------------------------------------------

    def _onboard(self, project: Project, force: bool) -> ProjectProfile:
        project_dir = workspace_dir(project.id, root=self.workspaces_root)
        base = sources.base_dir(project.id, self.workspaces_root)
        self._step(project, f"fetch_{project.source.kind.value}")
        fetched = self._fetch(project, project_dir, base, force)
        if fetched.cached:
            cached = self.projects.get_profile(project.id, fetched.fingerprint)
            if cached is not None:
                self._step(project, "cached", fingerprint=cached.fingerprint)
                return cached
        self._step(project, "secrets")
        findings = scan_workspace(base, policy=self.policy.redaction)
        if findings:
            self.events.append(project.id, None, SECRETS_EVENT,
                               {"counts": counts(findings), "total": len(findings)}, ACTOR)
        self._step(project, "detect")
        detection = detect(base, self.registry)
        self._step(project, "index")
        index = build_index(base, fetched.fingerprint)
        symbol_path = save_index(index, index_path(project_dir, fetched.fingerprint))
        self._step(project, "database")
        database = analyse_database(base, features=self.policy.features)
        self._step(project, "outline")
        outline = build_outline(base, detection, index, database)
        profile = ProjectProfile(
            project_id=project.id, fingerprint=fetched.fingerprint,
            language=detection.language, framework=detection.framework,
            package_manager=detection.package_manager,
            install_command=detection.install_command, build_command=detection.build_command,
            test_command=detection.test_command, start_command=detection.start_command,
            entry_points=detection.entry_points, file_count=fetched.file_count,
            outline=outline, symbol_index_path=str(symbol_path), database=database,
            baseline=None, mode=detection.mode, created_at=utcnow(),
            secret_findings=findings)
        self._step(project, "baseline", run=profile.mode.value == "full")
        baseline = run_baseline(base, profile, self.sandbox)
        profile = profile.model_copy(update={"baseline": baseline})
        self.projects.save_profile(profile)
        self._step(project, "done", fingerprint=profile.fingerprint, mode=profile.mode.value)
        return profile

    def _cached(self, project: Project, print_: str, base: Path, force: bool) -> bool:
        return (not force and base.is_dir()
                and self.projects.get_profile(project.id, print_) is not None)

    def _fetch(self, project: Project, project_dir: Path, base: Path, force: bool
               ) -> _Fetched:
        """Bring the source into `base/`, unless the cached profile still holds."""
        source = project.source
        limits = self.policy.limits
        if source.kind == SourceKind.github:
            staging = project_dir / "staging"
            result = sources.clone_github(source.url or "", source.branch, staging,
                                          limits=limits)
            print_ = fingerprint(staging, result.commit_sha)
            if self._cached(project, print_, base, force):
                sources.clear_dir(staging)
                return _Fetched(print_, cached=True)
            sources.clear_dir(base)
            staging.replace(base)
            return _Fetched(print_, result.file_count)
        if source.kind == SourceKind.local:
            folder = sources.check_local_source(source.path or "", self.allowed_roots)
            entries = sources.local_entries(folder, limits, exclude=[base])
            sources.check_limits(entries, limits)
            print_ = content_hash(entries)
            if self._cached(project, print_, base, force):
                return _Fetched(print_, cached=True)
            result = sources.copy_local(folder, base, limits=limits,
                                        allowed_roots=self.allowed_roots)
            return _Fetched(print_, result.file_count)
        print_ = fingerprint(sources.TEMPLATE_DIR)
        if self._cached(project, print_, base, force):
            return _Fetched(print_, cached=True)
        result = sources.init_new(base)
        return _Fetched(print_, result.file_count)


def onboard(project: Project, *, force: bool = False, conn: sqlite3.Connection | None = None,
            sandbox: SandboxClient | None = None, policy: Policy | None = None,
            registry: LanguageRegistry | None = None, workspaces_root: Path | None = None,
            allowed_roots: list[Path] | None = None) -> ProjectProfile:
    """Onboard `project` and return its profile (the cached one when the fingerprint
    matches and `force` is false). Raises `SourceRefused` for refused sources."""
    own = conn is None
    if conn is None:
        from factory.storage.migrate import open_database

        conn = open_database()
    try:
        return Onboarder(conn, sandbox=sandbox, policy=policy, registry=registry,
                         workspaces_root=workspaces_root,
                         allowed_roots=allowed_roots).onboard(project, force=force)
    finally:
        if own:
            conn.close()
