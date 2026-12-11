"""T01-16: build_gateway wiring and provider isolation (AC-M01-01)."""

import re
from pathlib import Path

import pytest
import yaml

from factory.core.interfaces import LLMGateway
from factory.core.settings import Settings
from factory.llm import GatewayRepos, build_gateway
from factory.llm.providers.http_template import HttpTemplateProvider
from factory.llm.providers.mock import MockProvider
from tests.unit.m01.conftest import REPO, make_request

FACTORY = REPO / "factory"
SDKS = re.compile(r"^\s*(?:import|from)\s+(openai|anthropic|google\.generativeai|google\.genai|"
                  r"mistralai|cohere|litellm|langchain\w*|ollama)\b", re.M)
HTTPX = re.compile(r"^\s*(?:import|from)\s+httpx\b", re.M)
LLM_MARKERS = re.compile(r"llm_api_key|LLM_API_KEY|chat/completions|/v1/messages|"
                         r"generateContent|LLMRequest|prompt_tokens", re.I)
MODEL_NAME = re.compile(r"\b(?:gpt-\d|gpt-4o|o\d-mini|claude-[a-z0-9]|gemini-\d|llama-?\d|"
                        r"mistral-[a-z]|command-r)", re.I)


def py_files(root: Path):
    return [p for p in root.rglob("*.py") if ".venv" not in p.parts]


def configured_model_names():
    models = yaml.safe_load((REPO / "config" / "models.yaml").read_text(encoding="utf-8"))
    return set(models["models"]) | set(models["tiers"].values())


def test_ac_m01_01_no_provider_sdk_anywhere():
    offenders = [str(p) for p in py_files(FACTORY) if SDKS.search(p.read_text("utf-8"))]
    assert offenders == []


def test_ac_m01_01_httpx_for_llm_calls_only_in_factory_llm():
    offenders = []
    for path in py_files(FACTORY):
        if path.is_relative_to(FACTORY / "llm"):
            continue
        text = path.read_text(encoding="utf-8")
        if HTTPX.search(text) and (LLM_MARKERS.search(text)
                                   or path.is_relative_to(FACTORY / "agents")):
            offenders.append(str(path))
    assert offenders == []


def test_ac_m01_01_no_model_names_in_code():
    names = configured_model_names()
    offenders = []
    for path in py_files(FACTORY) + py_files(REPO / "scripts"):
        text = path.read_text(encoding="utf-8")
        if MODEL_NAME.search(text) or any(re.search(rf"\b{re.escape(n)}\b", text)
                                          for n in names):
            offenders.append(str(path))
    assert offenders == []


def test_grep_catches_offenders(tmp_path):
    assert SDKS.search("import openai\n") and SDKS.search("from anthropic import X\n")
    assert HTTPX.search("import httpx\n") and LLM_MARKERS.search("LLM_API_KEY")
    assert MODEL_NAME.search('model = "gpt-4o-mini"')


async def test_build_gateway_from_settings_and_connection(db, tmp_path):
    settings = Settings(_env_file=None, factory_config_dir=REPO / "config")
    gw = build_gateway(settings, repos=db)
    assert isinstance(gw, LLMGateway) and isinstance(gw.provider, MockProvider)
    out = await gw.call(make_request("hello", run_id=None))
    assert out.content
    [row] = db.execute("SELECT run_id, status FROM usage_records").fetchall()
    assert tuple(row) == (None, "ok")


async def test_build_gateway_without_repos_stores_nothing():
    gw = build_gateway(Settings(_env_file=None, factory_config_dir=REPO / "config"),
                       repos=GatewayRepos())
    assert (await gw.call(make_request())).content


def test_build_gateway_follows_llm_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    gw = build_gateway(Settings(_env_file=None, factory_config_dir=REPO / "config"))
    assert isinstance(gw.provider, HttpTemplateProvider)


def test_build_gateway_policy_hot_reload_path(tmp_path):
    config = tmp_path / "config"
    (config / "providers").mkdir(parents=True)
    for name in ("policy.yaml", "models.yaml", "providers/mock.yaml"):
        (config / name).write_text((REPO / "config" / name).read_text("utf-8"), "utf-8")
    (config / "providers" / "mock.yaml").write_text(
        (REPO / "config" / "providers" / "mock.yaml").read_text("utf-8").replace(
            "fixtures_dir: fixtures/mock_llm", f"fixtures_dir: {REPO / 'fixtures' / 'mock_llm'}"),
        "utf-8")
    gw = build_gateway(Settings(_env_file=None, factory_config_dir=config))
    assert gw.limiter.max_in_flight == 3


@pytest.mark.parametrize("bad", ["../x", "nope"])
def test_build_gateway_bad_provider_is_config_error(monkeypatch, bad):
    from factory.core.errors import ConfigError

    monkeypatch.setenv("LLM_PROVIDER", bad)
    with pytest.raises(ConfigError):
        build_gateway(Settings(_env_file=None, factory_config_dir=REPO / "config"))
