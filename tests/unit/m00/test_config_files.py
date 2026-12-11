"""T00-02: config files exist with every section and default from the specification."""

from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[3] / "config"

POLICY_SECTIONS = {"budgets", "concurrency", "timeouts", "retries", "alerts", "limits",
                   "redaction", "agents", "classifier", "routes", "features"}


def load(name: str) -> dict:
    return yaml.safe_load((CONFIG / name).read_text(encoding="utf-8"))


def test_policy_has_all_sections() -> None:
    assert set(load("policy.yaml")) >= POLICY_SECTIONS


def test_policy_defaults() -> None:
    policy = load("policy.yaml")
    assert set(policy["budgets"]) == {"lean", "balanced", "thorough"}
    assert policy["retries"]["fix_loop_max"] == 2
    assert policy["retries"]["repair_calls"] == 1
    assert policy["alerts"]["pass_rate_threshold"] == 0.8
    assert policy["classifier"]["min_confidence"] == 0.7
    assert set(policy["agents"]) == {"classifier", "analyst", "architect", "spec_combined",
                                     "planner", "developer", "developer_fix", "qa", "reviewer"}
    assert set(policy["routes"]) == {"bug_fix", "feature", "new_app", "analysis_only"}


def test_all_feature_flags_present_and_off() -> None:
    features = load("policy.yaml")["features"]
    assert set(features) == {"bisect", "model_routing", "record_replay", "live_database",
                             "java_profile", "csharp_profile", "github_pr", "local_writeback",
                             "sse", "drag_drop", "notifications", "strategy_comparison"}
    assert not any(features.values())


def test_models_tiers_and_nullable_prices() -> None:
    models = load("models.yaml")
    assert set(models["tiers"]) == {"cheap", "strong"}
    for model in models["tiers"].values():
        assert model in models["models"]
        assert models["models"][model]["price_in_per_mtok"] is None


def test_mock_provider_config() -> None:
    mock = load("providers/mock.yaml")
    assert mock["name"] == "mock"
