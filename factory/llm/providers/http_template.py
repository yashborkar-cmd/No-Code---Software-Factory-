"""HTTP template provider: the competition adapter, configured entirely by
`config/providers/<name>.yaml` (request template, response map, error map). No provider
SDK, no reliance on JSON mode, function calling or streaming."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import Field, SecretStr, ValidationError

from factory.core.errors import (
    ConfigError,
    ParseError,
    ProviderFatal,
    ProviderRetryable,
    ProviderTimeout,
    RateLimited,
)
from factory.core.redaction import redact
from factory.core.settings import Settings
from factory.llm.providers.base import BaseLLMProvider, Capabilities, ProviderRequest
from factory.schemas.common import StrictModel, TokenSource
from factory.schemas.llm import LLMResponse, Message

BODY_EXCERPT = 500


class AuthConfig(StrictModel):
    header: str = "Authorization"
    format: str = "Bearer {api_key}"


class MessageFormat(StrictModel):
    role_key: str = "role"
    content_key: str = "content"


class ResponseMap(StrictModel):
    content: str
    input_tokens: str | None = None
    output_tokens: str | None = None
    total_tokens: str | None = None
    finish_reason: str | None = None
    model: str | None = None


class ErrorMap(StrictModel):
    rate_limited: list[int] = [429]
    retryable: list[int] = [500, 502, 503, 504]
    fatal: list[int] = [400, 401, 403, 404]
    retry_after_header: str = "Retry-After"
    fatal_body_patterns: list[str] = ["quota", "insufficient", "invalid api key"]


class HttpTimeouts(StrictModel):
    connect_s: float = Field(default=5, gt=0)
    read_s: float = Field(default=60, gt=0)


class RateLimitConfig(StrictModel):
    requests_per_minute: int | None = Field(default=None, gt=0)


class HttpTemplateConfig(StrictModel):
    name: str
    kind: Literal["http_template"] = "http_template"
    base_url: str
    path: str = ""
    method: str = "POST"
    auth: AuthConfig | None = AuthConfig()
    headers: dict[str, str] = {}
    request_template: dict[str, Any]
    message_format: MessageFormat = MessageFormat()
    capabilities: Capabilities = Capabilities()
    response_map: ResponseMap
    error_map: ErrorMap = ErrorMap()
    timeouts: HttpTimeouts = HttpTimeouts()
    rate_limit: RateLimitConfig = RateLimitConfig()


# ---- templates and JSON paths ---------------------------------------------------------

_WHOLE_RE = re.compile(r"^\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}$")
_PART_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_PATH_RE = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def render_template(template: Any, values: dict[str, Any]) -> Any:
    """Replace placeholders. A string that is exactly `"{{name}}"` becomes the Python
    value (a list stays a list, a number a number); placeholders inside other text are
    formatted as strings. An unknown placeholder raises ConfigError."""
    if isinstance(template, dict):
        return {k: render_template(v, values) for k, v in template.items()}
    if isinstance(template, list):
        return [render_template(v, values) for v in template]
    if isinstance(template, str):
        whole = _WHOLE_RE.match(template)
        if whole:
            return _value(whole.group(1), values)
        return _PART_RE.sub(lambda m: str(_value(m.group(1), values)), template)
    return template


def _value(name: str, values: dict[str, Any]) -> Any:
    if name not in values:
        raise ConfigError(f"unknown template placeholder: {name}")
    return values[name]


def resolve_path(data: Any, path: str | None) -> Any:
    """Resolve `a.b[0].c`; `None` on any missing step."""
    if not path:
        return None
    current = data
    for key, index in _PATH_RE.findall(path):
        if index:
            if not isinstance(current, list) or int(index) >= len(current):
                return None
            current = current[int(index)]
        else:
            if not isinstance(current, dict) or key not in current:
                return None
            current = current[key]
    return current


def fold_system(messages: list[Message]) -> list[Message]:
    """For providers without a system role: fold system text into the first user message."""
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    rest = [m for m in messages if m.role != "system"]
    if not system:
        return rest
    for i, m in enumerate(rest):
        if m.role == "user":
            rest[i] = Message(role="user", content=f"{system}\n\n{m.content}")
            return rest
    return [Message(role="user", content=system), *rest]


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a `Retry-After` header (number of seconds or an HTTP date)."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


@dataclass
class RawResponse:
    status: int
    headers: dict[str, str]
    text: str
    json: Any
    latency_ms: int


class HttpTemplateProvider(BaseLLMProvider):
    kind = "http_template"

    def __init__(self, config: HttpTemplateConfig, api_key: SecretStr | None = None, *,
                 secret_values: list[str] | None = None,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.config = config
        self.name = config.name
        self.capabilities = config.capabilities
        self.requests_per_minute = config.rate_limit.requests_per_minute
        self._api_key = api_key
        key = api_key.get_secret_value() if api_key else ""
        self._secret_values = [v for v in [key, *(secret_values or [])] if v]
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    @classmethod
    def from_config(cls, config: dict[str, Any], *, settings: Settings,
                    base_dir: Path) -> HttpTemplateProvider:
        try:
            parsed = HttpTemplateConfig.model_validate(config)
        except ValidationError as exc:
            raise ConfigError(f"invalid HTTP provider config {config.get('name')!r}: "
                              f"{exc}") from exc
        return cls(parsed, settings.llm_api_key, secret_values=settings.secret_values())

    # ---- request -------------------------------------------------------------------

    def redact_text(self, text: str) -> str:
        """Redact the API key and every other secret pattern from provider text."""
        return redact(text, "provider", secret_values=self._secret_values).text

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.config.headers}
        auth = self.config.auth
        if auth is not None:
            if "{api_key}" in auth.format and not self._api_key:
                raise ProviderFatal(f"{self.name}: LLM_API_KEY is not set")
            key = self._api_key.get_secret_value() if self._api_key else ""
            headers[auth.header] = auth.format.replace("{api_key}", key)
        return headers

    def build_body(self, req: ProviderRequest) -> Any:
        messages = req.messages if self.capabilities.system_role else fold_system(req.messages)
        fmt = self.config.message_format
        rendered = [{fmt.role_key: m.role, fmt.content_key: m.content} for m in messages]
        return render_template(self.config.request_template, {
            "model": req.model, "messages": rendered, "max_tokens": req.max_tokens,
            "temperature": req.temperature})

    def _url(self) -> str:
        return self.config.base_url.rstrip("/") + (
            "/" + self.config.path.lstrip("/") if self.config.path else "")

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            t = self.config.timeouts
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(t.read_s, connect=t.connect_s),
                transport=self._transport)
        return self._client

    async def raw_call(self, req: ProviderRequest) -> RawResponse:
        """Send one request; return the raw answer. Network failures raise
        ProviderTimeout or ProviderRetryable (never with secret values)."""
        body = self.build_body(req)
        headers = self._headers()
        start = time.perf_counter()
        try:
            resp = await self._get_client().request(self.config.method, self._url(),
                                                    json=body, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderTimeout(f"{self.name}: {type(exc).__name__}") from None
        except httpx.TransportError as exc:
            raise ProviderRetryable(f"{self.name}: connection error "
                                    f"({type(exc).__name__})") from None
        latency_ms = int((time.perf_counter() - start) * 1000)
        try:
            data = resp.json()
        except ValueError:
            data = None
        return RawResponse(status=resp.status_code, headers=dict(resp.headers),
                           text=resp.text, json=data, latency_ms=latency_ms)

    # ---- response -------------------------------------------------------------------

    def _excerpt(self, text: str, limit: int = BODY_EXCERPT) -> str:
        return self.redact_text(text[:limit])

    def classify_error(self, raw: RawResponse) -> Exception:
        """Status code map first; a fatal body pattern overrides a rate-limited or
        retryable status (some providers report exhausted quota as 429)."""
        emap = self.config.error_map
        body = raw.text.lower()
        detail = f"{self.name}: HTTP {raw.status}: {self._excerpt(raw.text, 200)}"
        pattern = next((p for p in emap.fatal_body_patterns if p.lower() in body), None)
        if raw.status in emap.fatal:
            return ProviderFatal(detail)
        if pattern is not None:
            return ProviderFatal(f"{detail} (matched {pattern!r})")
        if raw.status in emap.rate_limited:
            header = next((v for k, v in raw.headers.items()
                           if k.lower() == emap.retry_after_header.lower()), None)
            return RateLimited(detail, retry_after_s=parse_retry_after(header))
        if raw.status in emap.retryable or raw.status >= 500:
            return ProviderRetryable(detail)
        return ProviderFatal(detail)

    def interpret(self, raw: RawResponse, req: ProviderRequest) -> LLMResponse:
        if not 200 <= raw.status < 300:
            raise self.classify_error(raw)
        rmap = self.config.response_map
        content = resolve_path(raw.json, rmap.content)
        if not isinstance(content, str):
            raise ParseError(f"{self.name}: response has no content at "
                             f"{rmap.content!r}; body: {self._excerpt(raw.text)}")
        tin = _int_or_none(resolve_path(raw.json, rmap.input_tokens))
        tout = _int_or_none(resolve_path(raw.json, rmap.output_tokens))
        total = _int_or_none(resolve_path(raw.json, rmap.total_tokens))
        known = tin is not None and tout is not None
        if total is None and known:
            total = tin + tout
        model = resolve_path(raw.json, rmap.model)
        finish = resolve_path(raw.json, rmap.finish_reason)
        return LLMResponse(
            content=content, input_tokens=tin, output_tokens=tout, total_tokens=total,
            token_source=TokenSource.provider if known else TokenSource.unknown,
            model=model if isinstance(model, str) else req.model,
            latency_ms=raw.latency_ms,
            finish_reason=finish if isinstance(finish, str) else None,
            provider_meta={"provider": self.name, "status": raw.status})

    async def complete(self, req: ProviderRequest) -> LLMResponse:
        return self.interpret(await self.raw_call(req), req)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
