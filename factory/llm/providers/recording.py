"""Record and replay (`features.record_replay`).

`RecordingProvider` wraps the active provider and saves each successful exchange to
`<data>/recordings/<provider>/<hash>.json` (request already redacted by the gateway;
secret-setting values are scrubbed again here). `ReplayProvider` serves recordings by
hash and fails loudly on a miss, so replayed tests never reach a provider.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from factory.core.errors import ConfigError, ProviderFatal
from factory.core.paths import check_id, safe_join
from factory.core.settings import Settings
from factory.llm.cache import normalise_messages
from factory.llm.providers.base import BaseLLMProvider, Capabilities, ProviderRequest
from factory.llm.scrub import scrub_setting_values
from factory.schemas.llm import LLMResponse


def request_hash(req: ProviderRequest) -> str:
    """sha256 of model, normalised messages, max_tokens and temperature."""
    payload = {"model": req.model, "messages": normalise_messages(req.messages),
               "max_tokens": req.max_tokens, "temperature": float(req.temperature)}
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def recording_path(root: Path, provider: str, digest: str) -> Path:
    return safe_join(root, f"{check_id(provider, 'provider name')}/{digest}.json")


class RecordingProvider(BaseLLMProvider):
    kind = "recording"

    def __init__(self, inner: BaseLLMProvider, root: Path,
                 secret_values: Callable[[], Iterable[str]] = list) -> None:
        self.inner = inner
        self.name = inner.name
        self.capabilities = inner.capabilities
        self.requests_per_minute = inner.requests_per_minute
        self.root = Path(root)
        self._secret_values = secret_values

    @classmethod
    def from_config(cls, config: dict[str, Any], *, settings: Settings,
                    base_dir: Path) -> RecordingProvider:
        raise ConfigError("the recording provider wraps another provider; it has no YAML")

    async def complete(self, req: ProviderRequest) -> LLMResponse:
        resp = await self.inner.complete(req)
        values = list(self._secret_values())
        request = req.model_dump(mode="json")
        for message in request["messages"]:
            message["content"] = scrub_setting_values(message["content"], values)
        response = resp.model_dump(mode="json")
        response["content"] = scrub_setting_values(response["content"], values)
        digest = request_hash(req)
        path = recording_path(self.root, self.name, digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"hash": digest, "request": request, "response": response},
                                   indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8", newline="\n")
        return resp

    async def aclose(self) -> None:
        await self.inner.aclose()


class ReplayProvider(BaseLLMProvider):
    kind = "replay"

    def __init__(self, source: str, root: Path, *, name: str = "replay",
                 capabilities: Capabilities | None = None) -> None:
        self.name = name
        self.source = check_id(source, "provider name")
        self.root = Path(root)
        self.capabilities = capabilities or Capabilities()
        self.served = 0

    @classmethod
    def from_config(cls, config: dict[str, Any], *, settings: Settings,
                    base_dir: Path) -> ReplayProvider:
        source = config.get("source")
        if not isinstance(source, str):
            raise ConfigError("replay provider needs `source` (the recorded provider name)")
        root = Path(config.get("recordings_dir") or settings.factory_data_dir / "recordings")
        if not root.is_absolute() and "recordings_dir" in config:
            root = base_dir / root
        return cls(source, root, name=config.get("name", "replay"),
                   capabilities=Capabilities(**config.get("capabilities", {})))

    async def complete(self, req: ProviderRequest) -> LLMResponse:
        digest = request_hash(req)
        path = recording_path(self.root, self.source, digest)
        if not path.is_file():
            raise ProviderFatal(f"no recording for request {digest[:12]} ({self.source})")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            resp = LLMResponse.model_validate(data["response"])
        except (OSError, ValueError, KeyError, ValidationError) as exc:
            raise ProviderFatal(f"unreadable recording {digest[:12]}") from exc
        self.served += 1
        return resp
