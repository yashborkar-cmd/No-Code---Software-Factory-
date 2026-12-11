"""T01-19: recording and replay providers behind `features.record_replay` (AC-M01-14),
plus the recordings part of AC-M01-16."""

import json

import pytest

from factory.core.errors import ConfigError, ProviderFatal
from factory.core.settings import Settings
from factory.llm import GatewayRepos, build_gateway
from factory.llm.providers.base import ProviderRequest
from factory.llm.providers.mock import MockProvider
from factory.llm.providers.recording import RecordingProvider, ReplayProvider, request_hash
from factory.schemas.llm import Message
from tests.unit.m01.conftest import REPO, make_policy, make_request

ON = make_policy(features={"record_replay": True})
SETTINGS_KEY = "competition-key-FAKE-1a2b3c4d5e6f"
SECRET_LINE = 'smtp_password = "Sunset-Lake-2026"'


def settings(tmp_path, provider="mock", **extra):
    return Settings(_env_file=None, factory_config_dir=REPO / "config",
                    factory_data_dir=tmp_path / "data", llm_provider=provider, **extra)


REQUESTS = [make_request("plan it", agent="planner"),
            make_request("write code", agent="developer", ticket_key="LM-1"),
            make_request("review", agent="reviewer", temperature=0.3)]


async def run(gw):
    return [(await gw.call(r)).content for r in REQUESTS]


def test_request_hash_ignores_agent_and_line_endings():
    a = ProviderRequest(model="m", max_tokens=5, agent="qa",
                        messages=[Message(role="user", content="x\r\ny")])
    b = ProviderRequest(model="m", max_tokens=5, messages=[Message(role="user", content="x\ny")])
    assert request_hash(a) == request_hash(b)
    assert request_hash(a) != request_hash(b.model_copy(update={"model": "m2"}))


async def test_ac_m01_14_recorded_run_replays_with_zero_provider_calls(tmp_path):
    recorder = build_gateway(settings(tmp_path), ON, GatewayRepos())
    assert isinstance(recorder.provider, RecordingProvider)
    recorded = await run(recorder)
    files = list((tmp_path / "data" / "recordings" / "mock").glob("*.json"))
    assert len(files) == 3

    replayer = build_gateway(settings(tmp_path, "replay"), ON, GatewayRepos())
    assert isinstance(replayer.provider, ReplayProvider)
    assert await run(replayer) == recorded
    assert replayer.provider.served == 3


async def test_ac_m01_14_replay_miss_fails_loudly(tmp_path):
    replayer = build_gateway(settings(tmp_path, "replay"), ON, GatewayRepos())
    with pytest.raises(ProviderFatal, match="no recording"):
        await replayer.call(make_request("never recorded"))


def test_replay_needs_the_flag(tmp_path):
    with pytest.raises(ConfigError, match="record_replay"):
        build_gateway(settings(tmp_path, "replay"), make_policy(), GatewayRepos())


def test_flag_off_does_not_record(tmp_path):
    gw = build_gateway(settings(tmp_path), make_policy(), GatewayRepos())
    assert isinstance(gw.provider, MockProvider)


async def test_failed_calls_are_not_recorded(tmp_path, make_mock):
    rec = RecordingProvider(make_mock(script=["fatal"]), tmp_path / "rec")
    with pytest.raises(ProviderFatal):
        await rec.complete(ProviderRequest(model="m", max_tokens=5,
                                           messages=[Message(role="user", content="x")]))
    assert not (tmp_path / "rec").exists()


async def test_ac_m01_16_recordings_hold_no_raw_secrets(tmp_path):
    fixtures = tmp_path / "fx"
    (fixtures / "developer").mkdir(parents=True)
    (fixtures / "developer" / "default.yaml").write_text(
        f"response: 'key {SETTINGS_KEY}'\n", encoding="utf-8")
    from factory.llm.providers.mock import MockConfig

    s = settings(tmp_path, llm_api_key=SETTINGS_KEY)
    gw = build_gateway(s, ON, GatewayRepos(),
                       provider=MockProvider(MockConfig(fixtures_dir=str(fixtures))))
    out = await gw.call(make_request(f"{SECRET_LINE}\napi key {SETTINGS_KEY}"))
    assert SETTINGS_KEY not in out.content
    [path] = (tmp_path / "data" / "recordings" / "mock").glob("*.json")
    text = path.read_text(encoding="utf-8")
    assert "Sunset-Lake-2026" not in text and SETTINGS_KEY not in text
    assert "[REDACTED:" in json.loads(text)["request"]["messages"][0]["content"]
