"""`Deps`: everything the graph needs, injectable so tests swap in fakes.

Tests use the mock provider through the real gateway and a `FakeSandbox`
(`factory.orchestration.fakes`); production wires the gateway, the local sandbox and the
database from settings (`build_deps`).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

from factory.agents.analyst import Analyst
from factory.agents.architect import Architect
from factory.agents.classifier import Classifier
from factory.agents.developer import Developer
from factory.agents.planner import Planner
from factory.agents.qa import QAEngineer
from factory.agents.reviewer import Reviewer
from factory.agents.spec_combined import CombinedSpecAgent
from factory.core.interfaces import LLMGateway, SandboxClient
from factory.core.policy import Policy, PolicyStore
from factory.schemas.alerts import Alert
from factory.schemas.common import utcnow
from factory.schemas.project import Project, ProjectProfile
from factory.schemas.reports import ReviewIssue
from factory.schemas.runs import Delivery
from factory.storage.repos import (
    AlertRepo,
    DeliveryRepo,
    EventLog,
    JobQueue,
    ProjectRepo,
    RunRepo,
    UsageRepo,
)

if TYPE_CHECKING:
    from factory.orchestration.tickets import TicketService

SafetyScan = Callable[[Path, str | None, list[str]], list[ReviewIssue]]
Onboard = Callable[[Project], ProjectProfile]
BuildDelivery = Callable[[str, dict[str, Any], "Deps"], Delivery]
Notifier = Callable[[Alert], None]


def _default_scan(workspace: Path, language: str | None,
                  changed: list[str]) -> list[ReviewIssue]:
    from factory.sandbox.safety import scan

    return scan(workspace, language, changed)


@dataclass
class Agents:
    """One instance of each agent (stateless, so shared by every run)."""

    classifier: Classifier = field(default_factory=Classifier)
    analyst: Analyst = field(default_factory=Analyst)
    architect: Architect = field(default_factory=Architect)
    spec_combined: CombinedSpecAgent = field(default_factory=CombinedSpecAgent)
    planner: Planner = field(default_factory=Planner)
    developer: Developer = field(default_factory=Developer)
    qa: QAEngineer = field(default_factory=QAEngineer)
    reviewer: Reviewer = field(default_factory=Reviewer)


@dataclass
class Deps:
    """The graph's dependencies. Every database write happens on the event-loop thread
    through `conn`; sandbox calls run in worker threads and never touch the database."""

    conn: sqlite3.Connection
    gateway: LLMGateway
    sandbox: SandboxClient
    policy_source: Policy | PolicyStore | Callable[[], Policy]
    workspaces_root: Path
    data_dir: Path
    agents: Agents = field(default_factory=Agents)
    onboard: Onboard | None = None              # default: M03 `onboard()` on `conn`
    build_delivery: BuildDelivery | None = None  # default: M07 if present, else fallback
    notifier: Notifier | None = None            # M07 notifier (features.notifications)
    provider_check: Callable[[], Awaitable[bool]] | None = None   # alert 4 auto-resume
    safety_scan: SafetyScan = _default_scan
    index_backend: str | None = None            # "fallback" forces the M03 fallback parsers
    clock: Callable[[], datetime] = utcnow

    # ---- policy ------------------------------------------------------------------
    @property
    def policy(self) -> Policy:
        source = self.policy_source
        if isinstance(source, Policy):
            return source
        if isinstance(source, PolicyStore):
            return source.get()
        return source()

    # ---- repositories --------------------------------------------------------------
    @cached_property
    def tickets(self) -> TicketService:
        from factory.orchestration.tickets import TicketService

        return TicketService(self.conn)

    @cached_property
    def runs(self) -> RunRepo:
        return RunRepo(self.conn)

    @cached_property
    def projects(self) -> ProjectRepo:
        return ProjectRepo(self.conn)

    @cached_property
    def alerts(self) -> AlertRepo:
        return AlertRepo(self.conn)

    @cached_property
    def events(self) -> EventLog:
        return EventLog(self.conn)

    @cached_property
    def jobs(self) -> JobQueue:
        return JobQueue(self.conn)

    @cached_property
    def deliveries(self) -> DeliveryRepo:
        return DeliveryRepo(self.conn)

    @cached_property
    def usage(self) -> UsageRepo:
        return UsageRepo(self.conn)

    # ---- paths ---------------------------------------------------------------------
    @property
    def checkpoint_path(self) -> Path:
        return self.data_dir / "checkpoints.db"

    def onboard_project(self, project: Project) -> ProjectProfile:
        if self.onboard is not None:
            return self.onboard(project)
        from factory.onboarding.service import onboard

        return onboard(project, conn=self.conn, sandbox=self.sandbox, policy=self.policy,
                       workspaces_root=self.workspaces_root)


def build_deps(conn: sqlite3.Connection | None = None) -> Deps:
    """Production wiring from settings: database, gateway, local sandbox, policy store."""
    from factory.core.settings import get_settings
    from factory.llm import build_gateway
    from factory.sandbox.local import LocalSandbox
    from factory.storage.migrate import open_database

    settings = get_settings()
    conn = conn or open_database()
    store = PolicyStore(settings.factory_config_dir / "policy.yaml")
    gateway = build_gateway(settings, store, conn)
    sandbox: SandboxClient
    if settings.factory_broker_url:          # compose: only the broker holds the Docker socket
        from factory.sandbox.service.client import BrokerClient

        sandbox = BrokerClient(settings.factory_broker_url, Path(settings.factory_workspaces_dir))
    else:
        sandbox = LocalSandbox(policy=store.get())
    notifier = None
    if store.get().features.notifications:
        from factory.delivery.notify import build_notifier

        notifier = build_notifier(store.get(), settings)
    return Deps(conn=conn, gateway=gateway, sandbox=sandbox, policy_source=store,
                workspaces_root=Path(settings.factory_workspaces_dir),
                data_dir=Path(settings.factory_data_dir), notifier=notifier)


__all__ = ["Agents", "BuildDelivery", "Deps", "Notifier", "Onboard", "SafetyScan",
           "build_deps"]
