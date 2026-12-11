"""Interfaces between modules. Implementations live in their own modules:
LLMGateway (M01), SandboxClient (M02), Agent (M04), TicketWriter (M05)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import AwareDatetime, ConfigDict

from factory.core.policy import Policy
from factory.schemas.common import AgentName, StrictModel, ValidationLevel
from factory.schemas.llm import LLMRequest, LLMResponse
from factory.schemas.project import ProjectProfile
from factory.schemas.reports import TestReport
from factory.schemas.specs import Endpoint
from factory.schemas.tickets import LedgerState, Ticket, TicketLink, TicketMarker, TicketStatus

I = TypeVar("I", contravariant=True)  # noqa: E741 - names from the specification
O = TypeVar("O", covariant=True)  # noqa: E741


class PreviewHandle(StrictModel):
    id: str
    url: str
    container_id: str | None
    expires_at: AwareDatetime


@runtime_checkable
class LLMGateway(Protocol):
    async def call(self, request: LLMRequest) -> LLMResponse:
        """Raises BudgetExceeded or ProviderFatal; never ParseError (parsing is the caller's
        job)."""
        ...


@runtime_checkable
class SandboxClient(Protocol):
    def run_checks(self, workspace: Path, profile: ProjectProfile,
                   levels: list[ValidationLevel],
                   test_ids: list[str] | None = None) -> TestReport: ...

    def start_preview(self, workspace: Path, profile: ProjectProfile,
                      run_id: str) -> PreviewHandle: ...

    def stop_preview(self, preview_id: str) -> None: ...

    def run_smoke(self, handle: PreviewHandle, endpoints: list[Endpoint]) -> TestReport: ...


class AgentContext(StrictModel):
    """What an agent gets besides its input. Agents return typed output; they never
    write tickets or call other agents."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    gateway: LLMGateway
    run_id: str
    ticket_key: str | None
    policy: Policy
    profile: ProjectProfile | None


@runtime_checkable
class Agent(Protocol[I, O]):
    name: AgentName

    async def run(self, data: I, ctx: AgentContext) -> O: ...


@runtime_checkable
class TicketWriter(Protocol):
    """Implemented by M05's ticket service: the only writer of tickets."""

    def create(self, ticket: Ticket) -> Ticket: ...

    def move(self, key: str, to: TicketStatus, reason: str,
             actor: str = "orchestrator") -> None: ...

    def set_ledger(self, key: str, state: LedgerState) -> None: ...

    def comment(self, key: str, author: str, body: str) -> None: ...

    def link(self, link: TicketLink) -> None: ...

    def mark(self, key: str, marker: TicketMarker, on: bool = True) -> None: ...
