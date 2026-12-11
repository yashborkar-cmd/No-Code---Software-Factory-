# Mock LLM fixtures

Used by `factory/llm/providers/mock.py` (M01). One folder per agent. Each YAML file holds
one canned answer:

```yaml
match: "substring of the last user message"   # or
regex: "a regex searched in the last user message"
response: |
  the text the mock returns
```

Files are tried in name order; `default.yaml` (no `match`) is the agent's fallback, then
the top-level `default.yaml`. All content is fake.

## Flow fixtures (M04)

Matched on text the agents put in their prompts, so the default demo flows run offline:

| Flow | Request | Fixtures |
|---|---|---|
| New app (template) | "Build a to-do app ..." | `analyst/todo_app`, `architect/todo_app`, `developer/todo_t1_models`, `developer/todo_t2_router`, `developer/todo_t3_page`, `qa/todo_criteria` |
| Feature (`fixtures/repos/python_fastapi`) | "Add an endpoint to export leave requests as CSV" | `analyst/leaves_csv` (combined spec), `developer/leaves_csv`, `qa/leaves_csv` |
| Bug fix (`fixtures/repos/python_fastapi`) | "The leave balance goes negative ..." | `developer/balance_fix` (build mode), `developer/balance_fix_mode` (fix mode) |

The classifier and planner decide these flows by rules (no fixture needed);
`classifier/classify` and `planner/edges` answer their LLM fallbacks.
`tests/unit/m04/test_flows.py` runs each flow and the generated tests.
