"""T04-05: classifier rules, 20 labelled samples, LLM fallback (AC-M04-02)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from factory.agents.classifier import Classifier, apply_rules, complexity_of
from factory.agents.types import ClassifierInput
from factory.schemas.common import Complexity, Route, TaskType
from tests.unit.m04.conftest import make_ctx, make_policy, make_profile, write_fixture

SAMPLES = yaml.safe_load((Path(__file__).parent / "data" / "classifier_requests.yaml")
                         .read_text(encoding="utf-8"))
LIMITS = make_policy().classifier.complexity


def sample_input(sample: dict) -> ClassifierInput:
    profile = None
    if sample["code"] or sample.get("mode"):
        profile = make_profile(mode=sample.get("mode", "full"), file_count=40)
    return ClassifierInput(request=sample["request"], source_kind=sample["source"],
                           profile=profile)


def test_twenty_labelled_samples():
    assert len(SAMPLES) == 20
    assert {s["task_type"] for s in SAMPLES} == {t.value for t in TaskType}


async def test_ac_m04_02_rules_alone_route_at_least_17_of_20():
    correct, llm_calls = 0, 0
    for sample in SAMPLES:
        ctx, spy = make_ctx()
        profile = await Classifier().run(sample_input(sample), ctx)
        llm_calls += spy.calls
        if (profile.classified_by == "rules" and profile.task_type == sample["task_type"]
                and profile.route == sample["route"]):
            correct += 1
    assert correct >= 17, f"rules routed only {correct} of 20"
    assert llm_calls == 20 - correct


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["request"][:30] for s in SAMPLES])
async def test_ac_m04_02_each_sample_decided_by_rules_without_llm(sample):
    ctx, spy = make_ctx()
    profile = await Classifier().run(sample_input(sample), ctx)
    assert (profile.task_type, profile.route) == (sample["task_type"], sample["route"])
    assert profile.classified_by == "rules" and spy.calls == 0
    assert profile.confidence >= 0.7 and profile.reasons


async def test_ac_m04_02_llm_called_once_only_below_threshold():
    request = "Add CSV export to the report page; it currently fails with an error"
    data = ClassifierInput(request=request, source_kind="local", profile=make_profile())
    assert apply_rules(data).confidence == 0.5
    ctx, spy = make_ctx()
    profile = await Classifier().run(data, ctx)
    assert spy.calls == 1 and profile.classified_by == "llm"
    assert profile.task_type == TaskType.feature and profile.complexity == Complexity.medium
    request_sent = spy.requests[0]
    assert request_sent.agent == "classifier" and request_sent.prompt_version.startswith(
        "classifier@1+_shared@")
    assert request_sent.max_tokens == ctx.policy.agents.classifier.max_tokens
    assert "<<<DATA:request>>>" in spy.prompt() and request in spy.prompt()


async def test_unparseable_llm_answer_keeps_the_rules_choice(mock_dir):
    write_fixture(mock_dir, "classifier", "bad", "no idea")
    data = ClassifierInput(request="Refactor the parser and add a cache", source_kind="local",
                           profile=make_profile())
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    profile = await Classifier().run(data, ctx)
    assert spy.calls == 2      # the call and exactly one repair
    assert profile.classified_by == "rules" and profile.task_type == TaskType.refactor
    assert "LLM answer unusable, rules kept" in profile.reasons


async def test_llm_new_app_with_existing_code_becomes_feature(mock_dir):
    write_fixture(mock_dir, "classifier", "x", '{"task_type": "new_app", "complexity": "simple"}')
    data = ClassifierInput(request="Something about the dashboard", source_kind="github",
                           profile=make_profile())
    ctx, _ = make_ctx(fixtures_dir=mock_dir)
    profile = await Classifier().run(data, ctx)
    assert profile.task_type == TaskType.feature and profile.classified_by == "llm"


async def test_route_table_comes_from_policy():
    data = ClassifierInput(request="Fix the crash on login", source_kind="local",
                           profile=make_profile())
    ctx, _ = make_ctx()
    profile = await Classifier().run(data, ctx)
    table = ctx.policy.routes[Route.bug_fix]
    assert profile.route == Route.bug_fix and profile.agents == table.agents
    assert profile.validation == table.validation
    assert profile.parallel_groups == [["developer", "qa"]]
    assert not profile.needs_requirements and not profile.needs_architecture


async def test_new_app_needs_requirements_and_architecture():
    ctx, _ = make_ctx()
    profile = await Classifier().run(
        ClassifierInput(request="Build a to-do app", source_kind="new"), ctx)
    assert profile.route == Route.new_app and profile.confidence == 1.0
    assert profile.needs_requirements and profile.needs_architecture
    assert "source is a new project" in profile.reasons


def test_complexity_from_words_entities_integrations_and_repo_size():
    short = ClassifierInput(request="Fix the login crash", source_kind="local")
    assert complexity_of(short, LIMITS)[0] == Complexity.simple
    medium = ClassifierInput(request="Add departments, managers and approval rules to "
                             "leave requests with a history of changes", source_kind="local")
    assert complexity_of(medium, LIMITS)[0] == Complexity.medium
    integrations = ClassifierInput(request="Integrate Stripe payments and Slack alerts",
                                   source_kind="local")
    assert complexity_of(integrations, LIMITS)[0] == Complexity.complex
    big_repo = ClassifierInput(request="Fix the login crash", source_kind="local",
                               profile=make_profile(file_count=5000))
    level, reason = complexity_of(big_repo, LIMITS)
    assert level == Complexity.medium and "large repository" in reason
    long = ClassifierInput(request="word " * 200, source_kind="local")
    assert complexity_of(long, LIMITS)[0] == Complexity.complex


async def test_analysis_only_project_routes_without_llm():
    data = ClassifierInput(request="Whatever it is", source_kind="local",
                           profile=make_profile(mode="analysis_only"))
    ctx, spy = make_ctx()
    profile = await Classifier().run(data, ctx)
    assert profile.route == Route.analysis_only and spy.calls == 0
