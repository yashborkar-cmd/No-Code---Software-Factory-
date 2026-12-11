# M01 LLM gateway and providers: plan

## Approach

Build bottom-up: parsing and token helpers (pure), then providers (mock first), then the gateway pipeline, then the flagged extras. Everything is async (`httpx.AsyncClient`).

## Files

```
factory/llm/__init__.py           build_gateway(settings, policy, repos) factory function
factory/llm/gateway.py            Gateway (implements LLMGateway)
factory/llm/budget.py             BudgetTracker
factory/llm/cache.py              cache key + CacheRepo wrapper
factory/llm/router.py             ModelRouter
factory/llm/limiter.py            semaphore + requests-per-minute token bucket
factory/llm/usage.py              build and store UsageRecord; CostCalculator
factory/llm/tokens.py             estimate()
factory/llm/parsing.py            extract_json, repair_prompt, parse_file_blocks, parse_edit_blocks, is_truncated
factory/llm/providers/base.py     BaseLLMProvider, Capabilities, ProviderRequest
factory/llm/providers/mock.py     MockProvider + FaultScript
factory/llm/providers/http_template.py
factory/llm/providers/recording.py RecordingProvider, ReplayProvider
factory/llm/providers/registry.py load_provider(name) from config/providers/<name>.yaml
config/providers/mock.yaml, openai_compatible.yaml, competition.yaml (template with placeholders)
fixtures/mock_llm/<agent>/default.yaml
scripts/probe_provider.py
tests/unit/m01/...
tests/unit/m01/stub_server.py     tiny ASGI or http.server stub for provider tests
```

## Dependencies

`httpx`, `pyyaml` (already), `pytest-asyncio` (dev). No provider SDKs.

## Design notes

- JSON path resolver: support `a.b[0].c`; return `None` on any missing step. 40 lines, no library.
- Template rendering: walk the template; a string that is exactly `"{{name}}"` is replaced by the Python value; strings containing placeholders among other text are formatted as strings.
- Error classification order: status code map, then body patterns, then exception type (timeouts, connection errors as retryable).
- Usage rows go through `UsageRepo` from M00; the gateway also emits a `usage` event on the ticket when `ticket_key` is set (through `EventLog`), so the board's token counts update live.
- Keep the gateway free of agent knowledge except the router's tier rule.
- Probe script reuses the provider registry but not the gateway (no budgets, no cache, no DB).

## Test approach

All with the mock provider or the local stub server. Use `freezegun`-free time: inject a clock and a sleep function into the gateway so backoff tests run instantly.
