"""T01-01: token estimation and cost calculation (AC-M01-07)."""

import pytest

from factory.core.errors import ConfigError
from factory.llm.models import ModelsConfig, load_models
from factory.llm.tokens import estimate, estimate_messages
from factory.llm.usage import CostCalculator
from factory.schemas.common import CostSource, TokenSource
from factory.schemas.llm import Message

MODELS = ModelsConfig.model_validate({
    "tiers": {"cheap": "priced", "strong": "unpriced"},
    "models": {
        "priced": {"provider": "x", "price_in_per_mtok": 1.0, "price_out_per_mtok": 2.0},
        "unpriced": {"provider": "x"},
        "half": {"provider": "x", "price_in_per_mtok": 1.0},
    },
})


@pytest.mark.parametrize(("text", "tokens"), [("", 0), ("a", 1), ("abcd", 1), ("abcde", 2),
                                              ("x" * 400, 100)])
def test_estimate_is_ceil_len_over_4(text, tokens):
    assert estimate(text) == tokens


def test_estimate_messages_sums_contents():
    msgs = [Message(role="system", content="abcd"), Message(role="user", content="abcde")]
    assert estimate_messages(msgs) == 3


def test_ac_m01_07_cost_from_configured_price_with_provider_tokens():
    cost = CostCalculator(MODELS).compute("priced", 1_000_000, 500_000, TokenSource.provider)
    assert cost.cost_usd == pytest.approx(2.0)
    assert cost.cost_source == CostSource.configured_price


@pytest.mark.parametrize("model", ["unpriced", "half", "not-in-config"])
def test_ac_m01_07_unknown_price_gives_none_cost(model):
    cost = CostCalculator(MODELS).compute(model, 100, 100, TokenSource.provider)
    assert cost.cost_usd is None
    assert cost.cost_source == CostSource.unknown


def test_ac_m01_07_estimated_tokens_never_give_actual_cost():
    cost = CostCalculator(MODELS).compute("priced", 1_000_000, 0, TokenSource.estimated)
    assert cost.cost_usd is None
    assert cost.cost_source == CostSource.unknown
    assert cost.estimated_cost_usd == pytest.approx(1.0)


def test_ac_m01_07_unknown_tokens_give_none_cost():
    cost = CostCalculator(MODELS).compute("priced", None, 10, TokenSource.unknown)
    assert cost.cost_usd is None and cost.estimated_cost_usd is None


def test_repo_models_yaml_loads():
    models = load_models("config/models.yaml")
    assert models.default_model == models.tiers["cheap"]
    assert models.tier_model("strong") == models.tiers["strong"]
    with pytest.raises(ConfigError):
        models.tier_model("huge")


def test_invalid_models_yaml_raises_config_error(tmp_path):
    bad = tmp_path / "models.yaml"
    bad.write_text("tiers: {cheap: a}\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_models(bad)
