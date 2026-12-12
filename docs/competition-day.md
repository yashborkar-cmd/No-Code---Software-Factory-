# Competition-day runbook

Goal: point the factory at the organisers' LLM API **by changing configuration only** (no code),
check it, and keep a safe way back. About 15 minutes. Run everything from the repository root.

You need: the API documentation, the key, and a terminal. The stack can be running or not; after
steps 1, 2 and 4 restart it (`docker compose up -d`) so the services read the files again
(`config/` is mounted into the containers; the policy file reloads by itself, `.env` does not).

## Steps

1. **Put the key in `.env`.** `LLM_API_KEY=<key>` (never in a file under version control; `.env` is
   git-ignored). If the docs name a second secret, it goes in `.env` too and is read by
   `config/providers/competition.yaml` through `{api_key}`.

2. **Fill the provider file.** `config/providers/competition.yaml` is a template with `TODO`
   markers. If the organisers say "OpenAI compatible", copy the preset instead:
   `copy config\providers\openai_compatible.yaml config\providers\competition.yaml` (PowerShell) or
   `cp config/providers/openai_compatible.yaml config/providers/competition.yaml`. Then fill in
   from their documentation:

   | Field | What to put | Where the docs say it |
   |---|---|---|
   | `base_url`, `path`, `method` | the endpoint, for example `https://api.example.com/v1` and `/chat/completions` | "Endpoint" or "Base URL" |
   | `auth` | header name and format, for example `{header: Authorization, format: "Bearer {api_key}"}` or `{header: x-api-key, format: "{api_key}"}` | "Authentication" |
   | `headers` | any other fixed header (version, organisation) | "Headers" |
   | `request_template` | the request body; `{{model}}`, `{{messages}}`, `{{max_tokens}}`, `{{temperature}}` are filled in | "Request" example |
   | `message_format` | the keys of one message (`role`, `content`) | the `messages` example |
   | `capabilities` | `system_role: false` if there is no system role; `max_context` | "Limits" |
   | `response_map` | dotted paths to `content`, `input_tokens`, `output_tokens`, `finish_reason`, `model` in the response, for example `choices[0].message.content` | "Response" example |
   | `error_map` | which HTTP codes are rate limit (retried later), retryable, or fatal | "Errors" |
   | `rate_limit`, `timeouts` | the published requests per minute; read timeout | "Rate limits" |

3. **Probe it.**

   ```powershell
   python scripts/probe_provider.py --provider competition
   ```

   It sends one tiny request and prints the status, the latency, the raw response (key redacted)
   and what every `response_map` path resolved to. Exit code 0 means usable. Fix the file until
   `content` shows `OK` (or similar) and the token fields show numbers or `(not mapped)`.

4. **Set model names and prices.** `config/models.yaml`: put the organisers' model names under
   `tiers:` (`cheap` for routine calls, `strong` for hard ones) and in `models:` with
   `provider: competition`, the `context_window`, and `price_in_per_mtok` / `price_out_per_mtok`
   if prices are published. **Leave a price as `null` if you do not know it**: cost is then shown
   as unknown, never as zero.

5. **Run the benchmark bug fix once, for real.**

   ```powershell
   python -m benchmarks.run --provider competition --tasks bug-fix-python --strategies parallel --sandbox docker
   ```

   It writes `data/benchmarks/<time>.json`. Expect `validated=True` and a handful of calls. This
   is the check that the real model produces edits the factory can apply; the mock provider
   cannot tell you that. (`--sandbox fake` skips Docker if it is not running.)

6. **Switch.** In `.env`: `LLM_PROVIDER=competition`, then `docker compose up -d`. Run the demo
   requests (`docs/demo.md`) or your own. Metrics (`/metrics`) show tokens as `provider` or
   `estimated`.

7. **If anything fails, go back.** `.env`: `LLM_PROVIDER=mock_demo` (the demo fixtures) or
   `replay_demo` (the recorded backup run), then `docker compose up -d`. Nothing else changes.
   After step 5 succeeds, also record the good run as a second backup:

   ```powershell
   python -m benchmarks.run --provider competition --strategies parallel --record-to recordings
   ```

   (`recordings/` is git-ignored. Replay it by copying `config/providers/replay_demo.yaml`,
   setting `source:` to `competition` and `recordings_dir:` to `recordings`.)

## Rehearse it without the real API

`scripts/stub_llm_server.py` is an OpenAI-compatible server that answers from the recorded
backup run. Use it to practise steps 1 to 6 (this is also what the test
`tests/integration/m08/test_competition_runbook.py` does):

```powershell
python scripts/stub_llm_server.py --port 8799 --key stub-key
```

then use `base_url: http://127.0.0.1:8799/v1`, `LLM_API_KEY=stub-key`, and run the benchmark with
`--tasks bug-fix-python --strategies parallel`. The answers are the mock provider's, so only the
parallel-strategy recording is available.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Probe prints `401` or `403`, or "invalid api key" | Wrong key or wrong header format. Check `auth`: some APIs want `x-api-key: <key>` with no `Bearer`. A key with trailing spaces or quotes in `.env` fails too. |
| Probe prints `404` | `base_url` and `path` together are wrong. The probe prints the raw body; look for the real path in the docs. |
| Probe prints `400` "unknown field" or "invalid role" | The body differs from `request_template`. Compare with the docs' example; remove fields the API does not know (for example `temperature`). |
| `system_role` errors, or the API has no system role | Set `capabilities.system_role: false`: the factory folds the system prompt into the first user message. |
| `content` resolves to `null` | `response_map.content` path is wrong. Read the raw response in the probe output and copy the path (`choices[0].message.content`, `output.text`, `content[0].text` ...). |
| Token fields are `null` / "(not mapped)" | The API reports no usage, or under other names. Fix the paths if they exist. If not, leave them: tokens are then **estimated** (about 4 characters a token) and labelled `estimated` everywhere, including the comparison page. Cost stays unknown. |
| Run stops with alert 4 (provider failure) | Quota used up, key rejected, or a long outage. The run is checkpointed; fix the cause and click answer (`retry`) on the alert, or the worker retries by itself once the provider answers. |
| Many `429` or "rate limited" lines | Lower `rate_limit.requests_per_minute` to the published value; the factory then spaces calls out. |
| Replies cut off in the middle | `finish_reason` is `length`. Raise `max_tokens` for the agent in `config/policy.yaml` (`agents:`), or pick a model with a bigger answer limit. |
| The model wraps answers in prose or ```` ```text ```` fences | The factory reads blocks tolerantly and makes at most one repair call; if it keeps failing, use the `strong` tier for that agent (`features.model_routing`). |
| Costs show `unknown` | You left the prices `null`. That is correct when they are not published. |
| Benchmark `validated=False` with a real model | Open the JSON: `checks` lists what failed (route, a file that did not change, a missing text). Read the ticket history on the board for the cause. |

Keep `docs/demo.md` open as the order of the demo; its fallbacks refer back to step 7.
