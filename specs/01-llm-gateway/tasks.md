# M01 LLM gateway and providers: tasks

## Helpers

- [x] T01-01 `tokens.estimate` and `CostCalculator` (AC-M01-07). Proved by `tests/unit/m01/test_tokens_cost.py` (`test_ac_m01_07_*`). Decisions: `models.yaml` is read by `factory/llm/models.py` (`ModelsConfig`; prices are per 1M tokens); the default model is the cheap tier; estimated tokens give `cost_usd=None` with the estimate kept apart as `estimated_cost_usd`
- [x] T01-02 `parsing.extract_json` + `repair_prompt` (AC-M01-09). Proved by `tests/unit/m01/test_parsing_json.py` (`test_ac_m01_09_*`). Decisions: failures raise `JSONParseError`, a `ParseError` subclass carrying `errors` (field paths and messages only, never input values); a fenced block wins over earlier braces
- [x] T01-03 File and edit block parsers with path checks (AC-M01-10). Proved by `tests/unit/m01/test_parsing_blocks.py` (`test_ac_m01_10_*`). Decisions: unsafe paths raise `ParseError` (checked with `paths.is_safe_relative`, backslashes normalised); a code fence wrapping a whole block body is dropped; one EDIT block may hold several SEARCH/REPLACE pairs, each giving one `EditBlock`; unterminated or malformed blocks raise `ParseError`
- [x] T01-04 `is_truncated` + continuation helper (AC-M01-11). Proved by `tests/unit/m01/test_parsing_truncation.py` (`test_ac_m01_11_*`). Decision: the helper is `parsing.call_with_continuation(gateway, request)`; merged token counts are `None` when either part is unknown and the token source is the less certain one

## Providers

- [x] T01-05 `BaseLLMProvider`, `Capabilities`, registry loading YAML. Proved by `tests/unit/m01/test_registry.py`. Decisions: the YAML `kind` key picks the class (`mock`, `http_template` (default), `replay`); provider names must be safe ids and resolve through `paths.safe_join`; relative paths in a provider config resolve against the folder holding `config/`; `ProviderRequest` has an optional informational `agent` so the mock can pick fixtures
- [x] T01-06 Mock provider with fixtures, `report_usage`, latency (AC-M01-12). Proved by `tests/unit/m01/test_mock_provider.py` (fixture matching, `report_usage`, seeded latency, every default fixture validates against its contract). Decisions: a fixture has `match` (substring) or `regex`; lookup order is the agent folder by file name, its `default.yaml`, then `fixtures/mock_llm/default.yaml`; no match raises `ProviderFatal`; `latency_ms` is a number or a `[min, max]` range drawn from the seeded generator; the mock keeps requests in `received`
- [x] T01-07 Mock fault script: rate_limit, timeout, malformed, fatal, truncated (AC-M01-12). Proved by `tests/unit/m01/test_mock_faults.py` (`test_ac_m01_12_*`). Decisions: the script is consumed one entry per call, then the seeded `probabilities`, then `ok`; `reset()` replays the same sequence; `malformed` returns prose plus half the fixture, `truncated` half the fixture with finish reason `length`; `faults.retry_after_s` sets the `RateLimited` hint
- [x] T01-08 HTTP template provider: template render, response map, error map, system-role folding (AC-M01-08). Proved by `tests/unit/m01/test_http_template.py` (`test_ac_m01_08_*`, error map, Retry-After, redacted error text). Decisions: the API key comes from `LLM_API_KEY`; a missing key with an auth format that needs it raises `ProviderFatal` before sending; a fatal body pattern overrides a 429 or 5xx status (quota reported as 429); unmapped 5xx are retryable and other unmapped non-2xx fatal; connection errors raise `ProviderRetryable`; token counts are `provider` only when both input and output resolve, otherwise `unknown`; `raw_call` and `interpret` are separate so the probe script can show the raw answer
- [x] T01-09 Stub server tests for three response shapes (AC-M01-08). Proved by `tests/unit/m01/test_stub_server_shapes.py` (`test_ac_m01_08_*` for OpenAI-style, custom nested and no-system-role shapes, plus 429 with Retry-After and 401). The stub (`tests/unit/m01/stub_server.py`) is a `http.server` bound to 127.0.0.1 on a free port
- [x] T01-10 `openai_compatible.yaml` and `competition.yaml` template (AC-M01-02). Proved by `tests/unit/m01/test_provider_presets.py` (`test_ac_m01_02_*`: mock, openai_compatible, competition and a custom YAML chosen through `LLM_PROVIDER` only). `competition.yaml` is a template pointing at `example.invalid` with TODO notes

## Gateway

- [x] T01-11 Budget tracker (AC-M01-05). Proved by `tests/unit/m01/test_budget.py` (`test_ac_m01_05_*`) and, at gateway level, `test_gateway_budget_cache.py::test_ac_m01_05_*` (T01-14). Decisions: enforced kinds are `time`, `calls`, `tokens` (used + projected) and `cost` (known cost only; unknown cost is counted, never added as 0); retries are tracked for the snapshot, the per-task retry limit stays with the orchestrator; calls without a run id share one bucket with the default preset; `start()` can seed spent usage after a restart
- [x] T01-12 Cache key and lookup/store (AC-M01-06). Proved by `tests/unit/m01/test_cache_key.py` (`test_ac_m01_06_*`) and, at gateway level, `test_gateway_budget_cache.py::test_ac_m01_06_*` (T01-14). Decisions: normalisation is LF line endings, trailing spaces stripped per line and outer blank text stripped; the stored response always has `cached=False` and a hit is returned with `cached=True`
- [x] T01-13 Concurrency semaphore and rate limiter. Proved by `tests/unit/m01/test_limiter.py` (peak in-flight capped, token bucket burst, refill and wait with a fake clock). Decisions: `CallLimiter` = `asyncio.Semaphore(max_llm_in_flight)` plus a token bucket from the provider's `rate_limit.requests_per_minute` (bursts up to the per-minute number); the cap is read when the gateway is built
- [x] T01-14 Retry with backoff, `Retry-After`, fatal passthrough (AC-M01-03, AC-M01-04). Proved by `tests/unit/m01/test_gateway_retry.py` (`test_ac_m01_03_*`, `test_ac_m01_04_*`) and `tests/unit/m01/test_gateway_budget_cache.py` (`test_ac_m01_05_*`, `test_ac_m01_06_*`). Decisions: every `ProviderRetryable` (429, timeouts, 5xx, connection errors) is retried; the delay is `backoff_base_s * 2^(attempt-1)` capped at `backoff_max_s` plus up to 25% jitter, and never less than `Retry-After`; each provider call is bounded by `timeouts.llm_call_s`; the budget is checked again before every retry; a malformed provider body (`ParseError`) is retried like a transient error and, when attempts run out, re-raised as `ProviderFatal` because the gateway never raises `ParseError`; sleep, clock and jitter source are injected
- [x] T01-15 Usage rows per attempt + ticket usage event (AC-M01-07). Proved by `tests/unit/m01/test_gateway_usage.py` (`test_ac_m01_03_each_attempt_is_a_usage_row`, `test_ac_m01_07_*`, usage events). Decisions: failed attempts have `None` tokens, `unknown` source and `None` cost; a cache hit writes a row with `cache_hit=True` and 0 new tokens; the `usage` event goes to the ticket's project (looked up through the ticket, else the run) with actor = agent, and only when `ticket_key` is set; the run's preset (from `RunRepo`) chooses its budget, default `balanced`
- [ ] T01-16a Redaction step before budget and cache, per-run mapping, `redactions` on usage rows, `redaction` events (AC-M01-16)
- [ ] T01-16 `build_gateway` factory; grep test for provider isolation (AC-M01-01)

## Tools

- [ ] T01-17 `scripts/probe_provider.py` (AC-M01-15)

## Flagged extras

- [ ] T01-18 Model router with tier rules (`features.model_routing`) (AC-M01-13)
- [ ] T01-19 Recording and replay providers (`features.record_replay`) (AC-M01-14)

## Done when

- [ ] All AC-M01 tests pass; `specs/README.md` status updated
