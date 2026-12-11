"""T04-03: agents read `agents`, `classifier` and `routes` from the M00 policy only."""

from __future__ import annotations

import pytest

from factory.agents.base import BaseAgent
from factory.core.policy import AgentsPolicy
from factory.schemas.common import AgentName, Route
from factory.schemas.llm import Message
from tests.unit.m04.conftest import ScriptedGateway, make_policy, scripted_ctx


class Probe(BaseAgent):
    name = AgentName.developer
    prompt_name = "developer"
    limits_key = "developer"


@pytest.mark.parametrize("key", list(AgentsPolicy.model_fields))
def test_max_tokens_come_from_the_policy_section(key):
    policy = make_policy(agents={key: {"max_tokens": 1234, "timeout_s": 5}})
    ctx = scripted_ctx(ScriptedGateway("x"), policy)
    request = Probe().request(ctx, [Message(role="user", content="x")], prompt_version="v",
                              limits_key=key)
    assert request.max_tokens == 1234


def test_policy_has_every_route_and_the_classifier_section():
    policy = make_policy()
    assert set(policy.routes) == set(Route)
    assert policy.classifier.min_confidence == 0.7
    assert policy.classifier.complexity.simple_max_words > 0
