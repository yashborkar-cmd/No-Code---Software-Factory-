"""T08-13 (AC-M08-08): following docs/competition-day.md with the OpenAI-compatible preset
against a stub server works without a code change. Steps 2 to 6 are run for real; the stub
(scripts/stub_llm_server.py) answers from the recorded backup run."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

from benchmarks.run import main as benchmark_main
from benchmarks.tasks import ROOT
from factory.core.settings import get_settings

KEY = "stub-key-FAKE-0123456789"


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


stub_module = load_script("stub_llm_server")
probe_module = load_script("probe_provider")


@pytest.fixture
def rehearsal(tmp_path, monkeypatch):
    """Steps 1 and 2: the key in the environment, the preset copied to competition.yaml with
    the stub's address filled in."""
    index = stub_module.load_index(ROOT / "fixtures" / "recordings" / "mock")
    stub = stub_module.StubServer(index, KEY).start()
    config = tmp_path / "config"
    shutil.copytree(ROOT / "config", config)
    preset = (config / "providers" / "openai_compatible.yaml").read_text(encoding="utf-8")
    (config / "providers" / "competition.yaml").write_text(
        preset.replace("name: openai_compatible", "name: competition").replace(
            "https://api.openai.com/v1", stub.base_url), encoding="utf-8")
    monkeypatch.setenv("LLM_API_KEY", KEY)
    monkeypatch.setenv("FACTORY_CONFIG_DIR", str(config))
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    get_settings.cache_clear()
    yield stub, config, tmp_path
    stub.stop()
    get_settings.cache_clear()


def set_models(config: Path, price_in=None, price_out=None) -> None:
    """Step 4: the organisers' model names and prices."""
    path = config / "models.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["tiers"] = {"cheap": "comp-small", "strong": "comp-large"}
    data["models"] = {name: {"provider": "competition", "context_window": 32000,
                             "price_in_per_mtok": price_in, "price_out_per_mtok": price_out}
                      for name in ("comp-small", "comp-large")}
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


def run_benchmark(config: Path, out: Path) -> dict:
    code = benchmark_main(["--provider", "competition", "--tasks", "bug-fix-python",
                           "--strategies", "parallel", "--sandbox", "fake",
                           "--config-dir", str(config), "--output-dir", str(out)])
    (file,) = list(out.glob("*.json"))
    data = json.loads(file.read_text(encoding="utf-8"))
    assert code == 0, data
    return data["results"][0]


def test_ac_m08_08_the_runbook_works_against_a_stub_server_without_code_changes(
        rehearsal, capsys):
    stub, config, tmp = rehearsal
    # step 3: probe
    assert probe_module.main(["--provider", "competition"]) == 0
    out = capsys.readouterr().out
    assert "status: 200" in out and "choices[0].message.content -> \"OK\"" in out
    # step 4: model names and prices
    set_models(config, price_in=0.5, price_out=1.5)
    # step 5: the benchmark bug fix, for real, through HTTP
    row = run_benchmark(config, tmp / "out")
    assert row["status"] == "done" and row["validated"] and row["calls"] == 1
    assert stub.requests >= 2                         # the probe and the call(s)
    assert row["measured"]["tokens_in"] > 0 and row["measured"]["cost_usd"] > 0
    assert row["estimated"]["tokens_in"] is None      # reported by the provider, so not estimated


def test_prices_left_null_keep_the_cost_unknown_not_zero(rehearsal):
    _stub, config, tmp = rehearsal
    set_models(config)                                # step 4 with no published prices
    row = run_benchmark(config, tmp / "out")
    assert row["measured"]["tokens_in"] > 0 and row["measured"]["cost_usd"] is None


def test_a_provider_without_usage_gives_estimated_tokens_and_labels_them(tmp_path, monkeypatch):
    index = stub_module.load_index(ROOT / "fixtures" / "recordings" / "mock")
    stub = stub_module.StubServer(index, KEY, usage=False).start()
    try:
        config = tmp_path / "config"
        shutil.copytree(ROOT / "config", config)
        preset = (config / "providers" / "openai_compatible.yaml").read_text(encoding="utf-8")
        (config / "providers" / "competition.yaml").write_text(
            preset.replace("name: openai_compatible", "name: competition").replace(
                "https://api.openai.com/v1", stub.base_url), encoding="utf-8")
        monkeypatch.setenv("LLM_API_KEY", KEY)
        monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "data"))
        get_settings.cache_clear()
        row = run_benchmark(config, tmp_path / "out")
    finally:
        stub.stop()
        get_settings.cache_clear()
    assert row["measured"]["tokens_in"] is None and row["measured"]["cost_usd"] is None
    assert row["estimated"]["tokens_in"] > 0          # never mixed into the measured figures


def test_a_wrong_key_is_reported_by_the_probe(rehearsal, monkeypatch, capsys):
    monkeypatch.setenv("LLM_API_KEY", "the-wrong-key")
    get_settings.cache_clear()
    code = probe_module.main(["--provider", "competition"])
    captured = capsys.readouterr()
    assert code != 0 and "401" in captured.out + captured.err
    assert "the-wrong-key" not in captured.out + captured.err        # the key is never printed


def test_the_stub_refuses_what_it_has_no_recording_for(rehearsal):
    stub, _config, _tmp = rehearsal
    assert stub_module.lookup(stub.index, {"model": "x", "max_tokens": 5, "temperature": 0,
                                           "messages": [{"role": "user", "content": "unknown"}]}
                              ) is None


def test_the_runbook_names_every_step_and_the_way_back():
    text = (ROOT / "docs" / "competition-day.md").read_text(encoding="utf-8")
    for needle in ("LLM_API_KEY", "config/providers/competition.yaml", "probe_provider.py",
                   "config/models.yaml", "benchmarks.run", "LLM_PROVIDER=competition",
                   "LLM_PROVIDER=mock_demo", "replay_demo", "Troubleshooting"):
        assert needle in text, needle
    for symptom in ("401", "system_role", "estimated", "alert 4"):
        assert symptom in text, symptom
