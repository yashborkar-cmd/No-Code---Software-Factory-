"""Cache of deterministic LLM calls. Only redacted requests and responses are keyed and
stored (the gateway redacts first)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable

from factory.schemas.llm import LLMRequest, LLMResponse, Message
from factory.storage.repos.cache import CacheRepo


def normalise_messages(messages: Iterable[Message]) -> list[dict[str, str]]:
    """LF line endings, no trailing spaces per line, no leading/trailing blank text."""
    out = []
    for m in messages:
        text = m.content.replace("\r\n", "\n").replace("\r", "\n")
        text = "\n".join(line.rstrip() for line in text.split("\n")).strip()
        out.append({"role": m.role, "content": text})
    return out


def cache_key(*, provider: str, model: str, prompt_version: str,
              messages: Iterable[Message], max_tokens: int, temperature: float) -> str:
    """sha256 of the provider name, model, prompt version, normalised messages,
    max_tokens and temperature."""
    payload = {"provider": provider, "model": model, "prompt_version": prompt_version,
               "messages": normalise_messages(messages), "max_tokens": max_tokens,
               "temperature": float(temperature)}
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def is_cacheable(request: LLMRequest) -> bool:
    return request.cache_policy == "deterministic" and request.temperature == 0


class ResponseCache:
    def __init__(self, repo: CacheRepo | None) -> None:
        self.repo = repo

    def get(self, key: str) -> LLMResponse | None:
        if self.repo is None:
            return None
        hit = self.repo.get(key)
        return hit.model_copy(update={"cached": True}) if hit is not None else None

    def put(self, key: str, response: LLMResponse) -> None:
        if self.repo is not None:
            self.repo.put(key, response.model_copy(update={"cached": False}))
