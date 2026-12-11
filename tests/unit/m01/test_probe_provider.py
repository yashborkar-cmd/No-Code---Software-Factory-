"""T01-17: scripts/probe_provider.py (AC-M01-15). Runs against the local stub only."""

import importlib.util

import pytest

from factory.core.settings import get_settings
from tests.unit.m01.conftest import REPO
from tests.unit.m01.stub_server import StubReply, StubServer

KEY = "sk-test-FAKEprobeFAKEprobeFAKE0123456"


def load_script():
    spec = importlib.util.spec_from_file_location("probe_provider",
                                                  REPO / "scripts" / "probe_provider.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_API_KEY", KEY)
    monkeypatch.setenv("FACTORY_CONFIG_DIR", str(tmp_path / "config"))
    get_settings.cache_clear()
    yield tmp_path / "config"
    get_settings.cache_clear()


def write_config(config_dir, url):
    (config_dir / "providers").mkdir(parents=True)
    (config_dir / "models.yaml").write_text(
        (REPO / "config" / "models.yaml").read_text("utf-8"), "utf-8")
    text = (REPO / "config" / "providers" / "competition.yaml").read_text("utf-8")
    (config_dir / "providers" / "competition.yaml").write_text(
        text.replace("https://example.invalid/v1", url), "utf-8")


def test_ac_m01_15_probe_prints_raw_response_and_resolved_fields(env, capsys):
    body = {"model": "stub-1", "echo": f"auth was Bearer {KEY}",
            "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 6, "completion_tokens": 1, "total_tokens": 7}}
    with StubServer([StubReply(body=body)]) as stub:
        write_config(env, stub.url + "/v1")
        code = load_script().main(["--provider", "competition"])
    out = capsys.readouterr().out
    assert code == 0
    assert "status: 200" in out and "latency_ms:" in out
    assert '"finish_reason": "stop"' in out  # raw JSON
    assert 'content        choices[0].message.content -> "OK"' in out
    assert "input_tokens   usage.prompt_tokens -> 6" in out
    assert "token_source: provider" in out
    assert KEY not in out and "[REDACTED:" in out
    sent = stub.seen[0]
    assert sent.body["messages"] == [{"role": "user", "content": "Reply with the word OK"}]
    assert sent.body["model"] == "mock-cheap"


def test_ac_m01_15_probe_failure_exits_nonzero_without_key(env, capsys):
    with StubServer([StubReply(401, {"error": f"invalid api key {KEY}"})]) as stub:
        write_config(env, stub.url)
        code = load_script().main(["--provider", "competition", "--model", "x"])
    captured = capsys.readouterr()
    assert code == 1 and "status: 401" in captured.out
    assert "ProviderFatal" in captured.err
    assert KEY not in captured.out + captured.err


def test_probe_unmapped_path_shows_null(env, capsys):
    with StubServer([StubReply(body={"choices": [{"message": {"content": "OK"}}]})]) as stub:
        write_config(env, stub.url)
        code = load_script().main(["--provider", "competition"])
    out = capsys.readouterr().out
    assert code == 0 and "usage.prompt_tokens -> null" in out
    assert "token_source: unknown" in out


def test_probe_mock_and_missing_config(env, capsys):
    env.mkdir(parents=True)
    script = load_script()
    assert script.main(["--provider", "absent"]) == 2
    code = script.main(["--provider", "mock", "--config-dir", str(REPO / "config")])
    out = capsys.readouterr().out
    assert code == 0 and '"content": "OK"' in out


def test_probe_touches_no_database(env, tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    load_script().main(["--provider", "mock", "--config-dir", str(REPO / "config")])
    assert not (tmp_path / "data").exists()
