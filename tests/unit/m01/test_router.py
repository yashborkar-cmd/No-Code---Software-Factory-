"""T01-18: model routing by tier behind `features.model_routing` (AC-M01-13)."""

import pytest

from factory.llm.gateway import Gateway
from factory.llm.router import ModelRouter
from tests.unit.m01.conftest import make_policy, make_request

ON = make_policy(features={"model_routing": True})
OFF = make_policy()
ATTEMPTS = {"LM-1": 0, "LM-2": 1, "LM-3": 2}


def router(models, policy):
    return ModelRouter(models, lambda: policy, ticket_attempts=lambda key: ATTEMPTS.get(key, 0))


@pytest.mark.parametrize(("agent", "ticket", "tier"), [
    ("architect", None, "strong"),
    ("developer", "LM-2", "strong"), ("developer", "LM-3", "strong"),
    ("developer", "LM-1", "cheap"), ("developer", None, "cheap"),
    ("qa", "LM-2", "cheap"), ("analyst", None, "cheap"), ("classifier", None, "cheap"),
])
def test_ac_m01_13_tier_rules_with_routing_on(models, agent, ticket, tier):
    req = make_request(agent=agent, ticket_key=ticket)
    assert router(models, ON).pick(req) == models.tiers[tier]


def test_ac_m01_13_explicit_strong_tier_is_honoured(models):
    assert router(models, ON).pick(make_request(model_tier="strong")) == models.tiers["strong"]


@pytest.mark.parametrize("agent", ["architect", "developer", "qa"])
def test_routing_off_always_default_model(models, agent):
    req = make_request(agent=agent, ticket_key="LM-3", model_tier="strong")
    assert router(models, OFF).pick(req) == models.default_model


def test_router_without_ticket_lookup_keeps_cheap(models):
    r = ModelRouter(models, lambda: ON)
    assert r.pick(make_request(ticket_key="LM-3")) == models.tiers["cheap"]


async def test_ac_m01_13_gateway_sends_the_routed_model(make_mock, models, fake_time):
    mock = make_mock()
    gw = Gateway(mock, policy=ON, models=models, router=router(models, ON),
                 sleep=fake_time.sleep, clock=fake_time.clock)
    await gw.call(make_request(agent="architect"))
    await gw.call(make_request(agent="developer", ticket_key="LM-2"))
    await gw.call(make_request(agent="developer", ticket_key="LM-1"))
    assert [r.model for r in mock.received] == [models.tiers["strong"]] * 2 + [
        models.tiers["cheap"]]
