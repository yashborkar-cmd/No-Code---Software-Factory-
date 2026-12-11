"""T01-06: mock provider fixtures, report_usage and latency (AC-M01-12)."""

import pytest
from pydantic import BaseModel

from factory.core.errors import ConfigError, ProviderFatal
from factory.core.settings import Settings
from factory.llm.parsing import extract_json, parse_file_blocks
from factory.llm.providers.base import ProviderRequest
from factory.llm.providers.mock import MockConfig, MockProvider
from factory.llm.providers.registry import load_provider
from factory.schemas.common import TokenSource
from factory.schemas.plan import ImplementationPlan
from factory.schemas.reports import ReviewReport
from factory.schemas.specs import ArchitectureSpec, RequirementsSpec, TaskProfile
from tests.unit.m01.conftest import user


def req(text, agent="developer", model="mock-cheap"):
    return ProviderRequest(model=model, messages=user(text), max_tokens=100, agent=agent)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def provider(fixtures_dir):
    write(fixtures_dir / "developer" / "a_login.yaml", 'match: "login"\nresponse: LOGIN\n')
    write(fixtures_dir / "developer" / "b_regex.yaml", 'regex: "bug-\\\\d+"\nresponse: BUG\n')
    write(fixtures_dir / "developer" / "default.yaml", "response: DEV-DEFAULT\n")
    write(fixtures_dir / "default.yaml", "response: ANY\n")
    return MockProvider(MockConfig(fixtures_dir=str(fixtures_dir)))


@pytest.mark.parametrize(("text", "agent", "expected"), [
    ("add a login page", "developer", "LOGIN"),
    ("fix bug-42 please", "developer", "BUG"),
    ("something else", "developer", "DEV-DEFAULT"),
    ("something else", "qa", "ANY"),
    ("something else", None, "ANY"),
])
async def test_fixture_matching_first_match_wins(provider, text, agent, expected):
    assert (await provider.complete(req(text, agent))).content == expected


async def test_mock_records_what_it_received(provider):
    await provider.complete(req("hello"))
    assert [r.messages[-1].content for r in provider.received] == ["hello"]


async def test_no_matching_fixture_is_fatal(fixtures_dir):
    mock = MockProvider(MockConfig(fixtures_dir=str(fixtures_dir)))
    with pytest.raises(ProviderFatal):
        await mock.complete(req("x"))


async def test_invalid_fixture_is_config_error(fixtures_dir):
    write(fixtures_dir / "qa" / "default.yaml", "nothing: here\n")
    with pytest.raises(ConfigError):
        await MockProvider(MockConfig(fixtures_dir=str(fixtures_dir))).complete(req("x", "qa"))


async def test_report_usage_true_labels_counts_provider(provider):
    out = await provider.complete(req("abcdefgh"))
    assert out.input_tokens == 2 and out.output_tokens == 3 and out.total_tokens == 5
    assert out.token_source == TokenSource.provider
    assert out.model == "mock-cheap" and out.finish_reason == "stop"


async def test_report_usage_false_gives_no_counts(fixtures_dir, provider):
    mock = MockProvider(MockConfig(fixtures_dir=str(fixtures_dir), report_usage=False))
    out = await mock.complete(req("abcdefgh"))
    assert out.input_tokens is None and out.output_tokens is None
    assert out.token_source == TokenSource.unknown


async def test_simulated_latency_is_seeded(fixtures_dir, provider):
    slept: list[float] = []

    async def fake_sleep(s):
        slept.append(s)

    def run():
        return MockProvider(MockConfig(fixtures_dir=str(fixtures_dir), latency_ms=(300, 1500),
                                       seed=7), sleep=fake_sleep)

    for mock in (run(), run()):
        for _ in range(3):
            await mock.complete(req("x"))
    assert slept[:3] == slept[3:]
    assert all(0.3 <= s <= 1.5 for s in slept)


async def test_zero_latency_does_not_sleep(provider):
    async def boom(_):
        raise AssertionError("slept")

    provider._sleep = boom
    await provider.complete(req("x"))


def test_repo_mock_yaml_loads_through_registry(repo_root):
    mock = load_provider("mock", settings=Settings(), config_dir=repo_root / "config")
    assert isinstance(mock, MockProvider)
    assert mock.fixtures_dir == repo_root / "fixtures" / "mock_llm"


@pytest.mark.parametrize(("agent", "model"), [
    ("classifier", TaskProfile), ("analyst", RequirementsSpec),
    ("architect", ArchitectureSpec), ("planner", ImplementationPlan),
    ("reviewer", ReviewReport)])
async def test_repo_default_fixtures_match_the_contracts(repo_root, agent, model: BaseModel):
    mock = MockProvider(base_dir=repo_root)
    extract_json((await mock.complete(req("anything", agent))).content, model)


@pytest.mark.parametrize("agent", ["developer", "qa"])
async def test_repo_default_code_fixtures_parse(repo_root, agent):
    mock = MockProvider(base_dir=repo_root)
    assert parse_file_blocks((await mock.complete(req("anything", agent))).content)
