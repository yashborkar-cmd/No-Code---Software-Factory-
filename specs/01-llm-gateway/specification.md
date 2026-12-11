# M01 LLM gateway and providers: specification

## Purpose

The single path for every LLM call. It makes the factory work with any provider by configuration, enforces budgets, caches, retries, routes models, and records usage honestly.

## Scope

`factory/llm/`: gateway, provider base, mock provider, HTTP template provider, OpenAI-compatible preset, budget tracker, cache, rate limiter, usage recorder, token estimation, cost calculation, response parsing helpers, model routing, record and replay. Plus `scripts/probe_provider.py`.

## Gateway (`factory/llm/gateway.py`, implements `LLMGateway`)

`await gateway.call(request: LLMRequest) -> LLMResponse`, in this order:

0. **Redaction (always on, the final checkpoint).** Every message goes through `factory.core.redaction.redact(..., location="prompt", mapping=run_mapping)` with a per-run mapping, whatever the caller already did. The provider, the cache key, recordings and token estimates all see only the redacted text. The number of replacements is stored on the attempt's `UsageRecord.redactions`, and each new finding appends a `redaction` event (kind and placeholder only, never the value). Responses are scanned too: a secret value of the factory's own settings in a response is replaced before it reaches the caller.
1. **Budget check.** `BudgetTracker.check(run_id, projected)` where projected = estimated input tokens + `max_tokens`. Over budget raises `BudgetExceeded` before any network call.
2. **Model choice.** `ModelRouter.pick(request)` returns a model name from `config/models.yaml` by `model_tier`. With `features.model_routing` off, always the default model. With it on: cheap tier by default; strong tier for `architect`, and for a `developer` call whose `ticket_key` has `attempts >= 1`.
3. **Cache.** If `cache_policy == "deterministic"` and `temperature == 0`: key = sha256 of provider name, model, `prompt_version`, normalised messages, `max_tokens`, `temperature`. A hit returns the stored response with `cached=True` and records a usage row with `cache_hit=True` and zero new tokens.
4. **Concurrency.** An `asyncio.Semaphore(policy.concurrency.max_llm_in_flight)` plus an optional requests-per-minute limiter from the provider config.
5. **Provider call with retries.** `RateLimited` and `ProviderTimeout`: exponential backoff with jitter (`backoff_base_s * 2^attempt`, capped at `backoff_max_s`, honouring `Retry-After`), up to `provider_max_attempts`. `ProviderFatal` (401, 403, quota, unknown model): no retry, re-raised for alert 4. Each attempt is its own usage record.
6. **Usage.** Write a `UsageRecord` for every attempt: tokens with their `token_source`, cost from `CostCalculator`, latency, status, error type.
7. **Cache store** on success when cacheable.

The gateway never parses content. Callers use the helpers in `parsing.py`.

## Providers (`factory/llm/providers/`)

```python
class BaseLLMProvider(ABC):
    name: str
    capabilities: Capabilities   # system_role, json_mode, max_context, streaming (all informational)
    async def complete(self, req: ProviderRequest) -> LLMResponse: ...
```

`ProviderRequest`: `model`, `messages`, `max_tokens`, `temperature`.

### Mock provider (`mock.py`)

- Deterministic responses from fixture files: `fixtures/mock_llm/<agent>/*.yaml`, each with a `match` (substring or regex on the last user message) and a `response` (text). First match wins; a per-agent `default.yaml` is the fallback.
- Fault injection from config: probabilities or a fixed script of `ok`, `rate_limit`, `timeout`, `malformed`, `fatal`, `truncated` (finish reason `length`). Seeded so tests are reproducible.
- `report_usage: true | false` so both "provider counts" and "no counts" paths are testable. When true, counts are len(text)/4 and labelled `provider` (the mock pretends to be a provider).
- Simulated latency (configurable, default 0 in tests, about 300–1500 ms in demo mode).

### HTTP template provider (`http_template.py`), the competition adapter

Configured entirely by `config/providers/<name>.yaml`:

```yaml
name: competition
base_url: https://example.invalid/v1
path: /chat/completions
method: POST
auth: {header: Authorization, format: "Bearer {api_key}"}
headers: {}
request_template:            # JSON with placeholders
  model: "{{model}}"
  messages: "{{messages}}"   # list of {role, content}
  max_tokens: "{{max_tokens}}"
  temperature: "{{temperature}}"
message_format: {role_key: role, content_key: content}
capabilities: {system_role: true, json_mode: false, max_context: 32000, streaming: false}
response_map:                # dotted paths with [index]; missing path -> None
  content: choices[0].message.content
  input_tokens: usage.prompt_tokens
  output_tokens: usage.completion_tokens
  total_tokens: usage.total_tokens
  finish_reason: choices[0].finish_reason
  model: model
error_map:
  rate_limited: [429]
  retryable: [500, 502, 503, 504]
  fatal: [400, 401, 403, 404]
  retry_after_header: Retry-After
  fatal_body_patterns: ["quota", "insufficient", "invalid api key"]
timeouts: {connect_s: 5, read_s: 60}
rate_limit: {requests_per_minute: 60}
```

- If `system_role` is false, the system message is folded into the first user message.
- Placeholders replaced as JSON values (a list stays a list, a number stays a number).
- A response without the content path raises `ParseError` with the raw body truncated to 500 characters (secrets redacted).

### OpenAI-compatible preset (`config/providers/openai_compatible.yaml`)

Just a YAML preset for the HTTP template provider; no separate class.

## Token estimation and cost

- `tokens.estimate(text) -> int`: `ceil(len(text) / 4)`. Used only for budget projections and for usage rows when the provider gives no counts, labelled `estimated`.
- `CostCalculator`: `cost = in * price_in + out * price_out` from `models.yaml`, only when both prices are set and token source is `provider`. Otherwise `cost_usd = None`, `cost_source = unknown`. When the source is `estimated`, cost is computed but stored separately as `estimated_cost_usd` in `provider_meta` and never shown as actual.

## Budget tracker (`budget.py`)

Per run: limits from the run's preset. Tracks tokens (provider or estimated), cost (known only), wall time since run start, call count, retries. `check()` raises `BudgetExceeded(kind, used, limit)`. `snapshot()` returns a dict for state and the dashboard.

## Parsing helpers (`parsing.py`)

- `extract_json(text, model: type[BaseModel]) -> BaseModel`: find the first fenced ```json block or the outermost `{...}`; strip trailing commas and comments; validate. Raise `ParseError` with the validation errors.
- `repair_prompt(errors, schema_hint) -> list[Message]`: short message asking for the corrected JSON only. Callers use at most `retries.repair_calls` repairs.
- `parse_file_blocks(text) -> list[FileBlock]`: format `### FILE: <path>` ... `### END`. Paths validated with `safe_join` semantics (relative only).
- `parse_edit_blocks(text) -> list[EditBlock]`: format `### EDIT: <path>` / `<<<<<<< SEARCH` / `=======` / `>>>>>>> REPLACE` / `### END`.
- `is_truncated(resp)`: `finish_reason` in (`length`, `max_tokens`). Callers send one continuation ("continue exactly where you stopped") and concatenate.

## Record and replay (`features.record_replay`)

- Record mode: wraps the active provider; saves request hash, request (secrets stripped) and response to `data/recordings/<provider>/<hash>.json`.
- Replay provider: serves recordings by hash; a miss raises `ProviderFatal("no recording")` so tests fail loudly.

## Probe script (`scripts/probe_provider.py`)

`python scripts/probe_provider.py [--provider competition] [--model NAME]` sends one tiny request ("Reply with the word OK"), prints status code, latency, the raw JSON (key redacted), and what each `response_map` path resolved to. Exit code 0 on success. No factory state touched.

## Acceptance criteria

- **AC-M01-01** No agent or module other than `factory/llm` imports httpx for LLM calls or names a model; a test greps for it.
- **AC-M01-02** Switching `LLM_PROVIDER` between `mock`, `openai_compatible` and a custom YAML needs no code change.
- **AC-M01-03** Rate limits and timeouts retry with backoff and honour `Retry-After`; each attempt is a usage row.
- **AC-M01-04** Fatal errors are not retried and raise `ProviderFatal`.
- **AC-M01-05** A call that would exceed any budget raises `BudgetExceeded` without a network call.
- **AC-M01-06** Identical deterministic requests hit the cache; `temperature > 0` or `cache_policy="never"` never does.
- **AC-M01-07** Missing token counts are estimated and labelled `estimated`; unknown prices give `cost_usd=None`.
- **AC-M01-08** HTTP template provider works against a local stub server for: OpenAI-style, a custom nested response, a provider without system role.
- **AC-M01-09** `extract_json` handles fenced JSON, bare JSON with prose around it, trailing commas; reports useful errors otherwise.
- **AC-M01-10** File and edit block parsers reject absolute paths and `..`.
- **AC-M01-11** Truncated output triggers exactly one continuation call.
- **AC-M01-12** Mock fault injection reproduces each fault deterministically with a seed.
- **AC-M01-13** (flag) Model routing picks the strong tier for architect calls and developer retries.
- **AC-M01-14** (flag) A recorded run replays with zero provider calls.
- **AC-M01-15** The probe script prints the raw response and resolved fields, with the key redacted.
- **AC-M01-16** A request whose messages contain every sample from `fixtures/redaction/secrets/` reaches the mock provider with placeholders only (the mock records what it received); the usage row has the right `redactions` count; no raw value appears in the cache table, recordings, events or logs.
