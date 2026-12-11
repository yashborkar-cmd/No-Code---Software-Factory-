"""T01-10: provider presets; switching LLM_PROVIDER needs no code change (AC-M01-02)."""

import pytest

from factory.core.settings import Settings
from factory.llm.providers.http_template import HttpTemplateProvider
from factory.llm.providers.mock import MockProvider
from factory.llm.providers.registry import load_provider

PRESETS = ["openai_compatible", "competition"]


@pytest.mark.parametrize(("name", "cls"), [("mock", MockProvider),
                                           ("openai_compatible", HttpTemplateProvider),
                                           ("competition", HttpTemplateProvider)])
def test_ac_m01_02_switch_provider_by_environment(monkeypatch, repo_root, name, cls):
    monkeypatch.setenv("LLM_PROVIDER", name)
    provider = load_provider(settings=Settings(_env_file=None),
                             config_dir=repo_root / "config")
    assert isinstance(provider, cls) and provider.name == name


def test_ac_m01_02_custom_yaml_needs_no_code(monkeypatch, tmp_path, repo_root):
    providers = tmp_path / "config" / "providers"
    providers.mkdir(parents=True)
    text = (repo_root / "config" / "providers" / "openai_compatible.yaml").read_text("utf-8")
    (providers / "acme.yaml").write_text(
        text.replace("name: openai_compatible", "name: acme")
            .replace("https://api.openai.com/v1", "https://acme.example.invalid"),
        encoding="utf-8")
    monkeypatch.setenv("LLM_PROVIDER", "acme")
    provider = load_provider(settings=Settings(_env_file=None), config_dir=tmp_path / "config")
    assert isinstance(provider, HttpTemplateProvider)
    assert provider.config.base_url == "https://acme.example.invalid"


@pytest.mark.parametrize("name", PRESETS)
def test_presets_render_an_openai_style_body(repo_root, name):
    from factory.llm.providers.base import ProviderRequest
    from factory.schemas.llm import Message

    provider = load_provider(name, settings=Settings(_env_file=None),
                             config_dir=repo_root / "config")
    body = provider.build_body(ProviderRequest(model="m", max_tokens=5, messages=[
        Message(role="user", content="hi")]))
    assert body == {"model": "m", "messages": [{"role": "user", "content": "hi"}],
                    "max_tokens": 5, "temperature": 0}
    assert provider.requests_per_minute == 60


def test_competition_template_points_nowhere_real(repo_root):
    provider = load_provider("competition", settings=Settings(_env_file=None),
                             config_dir=repo_root / "config")
    assert provider.config.base_url.endswith(".invalid/v1")
