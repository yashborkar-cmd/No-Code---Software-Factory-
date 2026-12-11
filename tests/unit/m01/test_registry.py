"""T01-05: provider base, capabilities and the YAML registry."""

import pytest

from factory.core.errors import ConfigError
from factory.core.settings import Settings
from factory.llm.providers import registry
from factory.llm.providers.base import BaseLLMProvider, Capabilities, ProviderRequest
from factory.schemas.llm import LLMResponse


class EchoProvider(BaseLLMProvider):
    kind = "echo"

    def __init__(self, name, capabilities, base_dir):
        self.name, self.capabilities, self.base_dir = name, capabilities, base_dir

    @classmethod
    def from_config(cls, config, *, settings, base_dir):
        return cls(config["name"], Capabilities(**config.get("capabilities", {})), base_dir)

    async def complete(self, req: ProviderRequest) -> LLMResponse:
        return LLMResponse(content=req.messages[-1].content, input_tokens=None,
                           output_tokens=None, total_tokens=None, token_source="unknown",
                           model=req.model, latency_ms=0, finish_reason="stop",
                           provider_meta={})


@pytest.fixture
def config_dir(tmp_path):
    registry.register_kind("echo", f"{__name__}:EchoProvider")
    (tmp_path / "config" / "providers").mkdir(parents=True)
    return tmp_path / "config"


def test_capabilities_defaults_and_validation():
    caps = Capabilities()
    assert caps.system_role and not caps.json_mode and not caps.streaming
    with pytest.raises(ValueError):
        Capabilities(max_context=0)
    with pytest.raises(ValueError):
        Capabilities(tools=True)


async def test_load_provider_by_name_from_yaml(config_dir):
    (config_dir / "providers" / "mine.yaml").write_text(
        "kind: echo\ncapabilities: {system_role: false, max_context: 8000}\n", encoding="utf-8")
    provider = registry.load_provider("mine", settings=Settings(), config_dir=config_dir)
    assert isinstance(provider, EchoProvider)
    assert provider.name == "mine"
    assert provider.capabilities.system_role is False
    assert provider.base_dir == config_dir.parent
    out = await provider.complete(ProviderRequest(model="m", max_tokens=5, messages=[
        {"role": "user", "content": "hi"}]))
    assert out.content == "hi"


def test_load_provider_defaults_to_llm_provider_setting(config_dir):
    (config_dir / "providers" / "other.yaml").write_text("kind: echo\n", encoding="utf-8")
    settings = Settings(llm_provider="other")
    assert registry.load_provider(settings=settings, config_dir=config_dir).name == "other"


@pytest.mark.parametrize("name", ["../policy", "a/b", "", "x.yaml"])
def test_invalid_provider_names_are_refused(config_dir, name):
    with pytest.raises(ConfigError):
        registry.load_provider_config(name, config_dir)


def test_missing_and_unknown_kind_raise_config_error(config_dir):
    with pytest.raises(ConfigError, match="no provider config"):
        registry.load_provider_config("absent", config_dir)
    (config_dir / "providers" / "odd.yaml").write_text("kind: telepathy\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown provider kind"):
        registry.load_provider("odd", settings=Settings(), config_dir=config_dir)
    (config_dir / "providers" / "list.yaml").write_text("- a\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        registry.load_provider_config("list", config_dir)
