"""Check a provider configuration before using it (competition day: run this first).

    python scripts/probe_provider.py [--provider competition] [--model NAME]

Sends one tiny request ("Reply with the word OK"), prints the status code, latency, the
raw JSON (API key and other secrets redacted) and what each `response_map` path
resolved to. Exit code 0 on success. No factory state is touched: no budgets, no cache,
no database.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from factory.core.errors import ConfigError, FactoryError
from factory.core.settings import get_settings
from factory.llm.models import load_models
from factory.llm.providers.base import BaseLLMProvider, ProviderRequest
from factory.llm.providers.http_template import HttpTemplateProvider, resolve_path
from factory.llm.providers.registry import build_provider, load_provider_config
from factory.schemas.llm import Message

PROMPT = "Reply with the word OK"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--provider", help="provider config name (default: LLM_PROVIDER)")
    parser.add_argument("--model", help="model name (default: the cheap tier in models.yaml)")
    parser.add_argument("--config-dir", type=Path, help="config folder (default: ./config)")
    parser.add_argument("--max-tokens", type=int, default=16)
    return parser


async def _probe_http(provider: HttpTemplateProvider, req: ProviderRequest) -> int:
    raw = await provider.raw_call(req)
    print(f"status: {raw.status}")
    print(f"latency_ms: {raw.latency_ms}")
    body = json.dumps(raw.json, indent=2, ensure_ascii=False) if raw.json is not None \
        else raw.text
    print("raw response:")
    print(provider.redact_text(body))
    print("response_map:")
    for field, path in provider.config.response_map.model_dump().items():
        value = resolve_path(raw.json, path)
        shown = provider.redact_text(json.dumps(value, ensure_ascii=False))
        print(f"  {field:<14} {path or '(not mapped)'} -> {shown}")
    resp = provider.interpret(raw, req)
    print(f"token_source: {resp.token_source.value}")
    return 0


async def _probe_other(provider: BaseLLMProvider, req: ProviderRequest) -> int:
    resp = await provider.complete(req)
    print("status: ok (non-HTTP provider)")
    print(f"latency_ms: {resp.latency_ms}")
    print("response:")
    print(json.dumps(resp.model_dump(mode="json"), indent=2, ensure_ascii=False))
    return 0


async def probe(provider_name: str | None, model: str | None, config_dir: Path | None,
                max_tokens: int = 16) -> int:
    settings = get_settings()
    config_dir = Path(config_dir or settings.factory_config_dir)
    name = provider_name or settings.llm_provider
    try:
        config = load_provider_config(name, config_dir)
        provider = build_provider(config, settings=settings, base_dir=config_dir.parent)
        model = model or load_models(config_dir / "models.yaml").default_model
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    print(f"provider: {provider.name} ({config.get('kind', 'http_template')})")
    print(f"model: {model}")
    req = ProviderRequest(model=model, max_tokens=max_tokens, temperature=0, agent=None,
                          messages=[Message(role="user", content=PROMPT)])
    try:
        if isinstance(provider, HttpTemplateProvider):
            return await _probe_http(provider, req)
        return await _probe_other(provider, req)
    except FactoryError as exc:
        print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        await provider.aclose()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return asyncio.run(probe(args.provider, args.model, args.config_dir, args.max_tokens))


if __name__ == "__main__":
    sys.exit(main())
