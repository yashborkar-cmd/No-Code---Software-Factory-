"""Load a provider by name from `config/providers/<name>.yaml`. Switching providers is a
configuration change (`LLM_PROVIDER`), never a code change."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import yaml

from factory.core.errors import ConfigError, PathViolation
from factory.core.paths import check_id, safe_join
from factory.core.settings import Settings, get_settings
from factory.llm.providers.base import BaseLLMProvider

# kind -> "module:Class". The `kind` key in the YAML picks the class.
_KINDS: dict[str, str] = {
    "mock": "factory.llm.providers.mock:MockProvider",
    "http_template": "factory.llm.providers.http_template:HttpTemplateProvider",
    "replay": "factory.llm.providers.recording:ReplayProvider",
}


def register_kind(kind: str, target: str) -> None:
    """Register a provider class (`"module:Class"`) for a `kind` value."""
    _KINDS[kind] = target


def provider_config_path(name: str, config_dir: Path) -> Path:
    try:
        check_id(name, "provider name")
        return safe_join(config_dir, f"providers/{name}.yaml")
    except PathViolation as exc:
        raise ConfigError(f"invalid provider name: {name!r}") from exc


def load_provider_config(name: str, config_dir: Path | None = None) -> dict[str, Any]:
    """The parsed YAML of provider `name`. Raises ConfigError."""
    config_dir = Path(config_dir or get_settings().factory_config_dir)
    path = provider_config_path(name, config_dir)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"no provider config for {name!r} in {config_dir}") from exc
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read provider config {name!r}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"provider config {name!r} must be a mapping")
    data.setdefault("name", name)
    return data


def provider_class(kind: str) -> type[BaseLLMProvider]:
    target = _KINDS.get(kind)
    if target is None:
        raise ConfigError(f"unknown provider kind: {kind!r}")
    module, _, cls = target.partition(":")
    return getattr(importlib.import_module(module), cls)


def build_provider(config: dict[str, Any], *, settings: Settings | None = None,
                   base_dir: Path | None = None) -> BaseLLMProvider:
    settings = settings or get_settings()
    kind = config.get("kind", "http_template")
    base = Path(base_dir) if base_dir is not None else Path(settings.factory_config_dir).parent
    return provider_class(kind).from_config(config, settings=settings, base_dir=base)


def load_provider(name: str | None = None, *, settings: Settings | None = None,
                  config_dir: Path | None = None) -> BaseLLMProvider:
    """Load provider `name` (default: `LLM_PROVIDER`)."""
    settings = settings or get_settings()
    config_dir = Path(config_dir or settings.factory_config_dir)
    config = load_provider_config(name or settings.llm_provider, config_dir)
    return build_provider(config, settings=settings, base_dir=config_dir.parent)
