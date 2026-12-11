"""T00-11: interfaces, PreviewHandle and AgentContext."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from factory.core.interfaces import (
    Agent,
    AgentContext,
    LLMGateway,
    PreviewHandle,
    SandboxClient,
    TicketWriter,
)
from factory.core.policy import load_policy
from factory.schemas import LLMRequest, LLMResponse, Message

POLICY = load_policy(Path(__file__).resolve().parents[3] / "config" / "policy.yaml")


class FakeGateway:
    async def call(self, request: LLMRequest) -> LLMResponse:
        return LLMResponse(content="echo:" + request.messages[-1].content, input_tokens=None,
                           output_tokens=None, total_tokens=None, token_source="unknown",
                           model="fake", latency_ms=0, finish_reason="stop", provider_meta={})


class EchoAgent:
    name = "classifier"

    async def run(self, data: str, ctx: AgentContext) -> str:
        request = LLMRequest(agent=self.name, messages=[Message(role="user", content=data)],
                             max_tokens=ctx.policy.agents.classifier.max_tokens,
                             prompt_version="1", run_id=ctx.run_id, ticket_key=ctx.ticket_key)
        return (await ctx.gateway.call(request)).content


class FakeSandbox:
    def run_checks(self, workspace, profile, levels, test_ids=None): ...
    def start_preview(self, workspace, profile, run_id): ...
    def stop_preview(self, preview_id): ...
    def run_smoke(self, handle, endpoints): ...


class FakeTickets:
    def create(self, ticket): return ticket
    def move(self, key, to, reason, actor="orchestrator"): ...
    def set_ledger(self, key, state): ...
    def comment(self, key, author, body): ...
    def link(self, link): ...
    def mark(self, key, marker, on=True): ...


def test_fakes_satisfy_protocols() -> None:
    assert isinstance(FakeGateway(), LLMGateway)
    assert isinstance(FakeSandbox(), SandboxClient)
    assert isinstance(FakeTickets(), TicketWriter)
    assert isinstance(EchoAgent(), Agent)
    assert not isinstance(object(), LLMGateway)


async def test_agent_runs_through_context() -> None:
    ctx = AgentContext(gateway=FakeGateway(), run_id="r1", ticket_key="LM-1", policy=POLICY,
                       profile=None)
    assert await EchoAgent().run("hi", ctx) == "echo:hi"


def test_agent_context_rejects_non_gateway() -> None:
    with pytest.raises(ValidationError):
        AgentContext(gateway=object(), run_id="r1", ticket_key=None, policy=POLICY, profile=None)


def test_preview_handle_round_trip() -> None:
    handle = PreviewHandle(id="pv1", url="http://127.0.0.1:41234", container_id=None,
                           expires_at=datetime(2026, 12, 11, 10, tzinfo=UTC))
    assert PreviewHandle.model_validate_json(handle.model_dump_json()) == handle
