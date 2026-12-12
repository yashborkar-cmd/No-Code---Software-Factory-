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

## Benchmark fixtures (M08)

`benchmark_*.yaml` in the agent folders make the four tasks of `benchmarks/tasks.yaml` pass on the
mock provider under every strategy. The request text in `tasks.yaml` is what they match on.

| Task | Request starts | Fixtures |
|---|---|---|
| `bug-fix-python` | "The leave balance goes negative ..." | the existing `developer/balance_fix` (build mode) |
| `feature-node-summary` | "Add an endpoint GET /orders/summary ..." | `analyst/benchmark_orders_summary` (combined call), `analyst/benchmark_orders_summary_requirements` and `architect/benchmark_orders_summary` (separate calls, sequential strategy), `developer/benchmark_orders_summary`, `qa/benchmark_orders_summary` |
| `new-app-leave-management` | "Build an employee leave management app ..." | `analyst/benchmark_leave_app`, `architect/benchmark_leave_app`, `developer/benchmark_leave_t1_models`, `_t2_router`, `_t3_page`, `qa/benchmark_leave_app` |
| `feature-python-table` | "Add a leave_balances table ..." | `analyst/benchmark_balances_table` (+ `_requirements`), `architect/benchmark_balances_table`, `developer/benchmark_balances_t1_model`, `_t2_router`, `qa/benchmark_balances_table` |

The combined spec call (adaptive, parallel) and the separate analyst call (sequential) use the
same agent folder. The combined prompt carries a `Language: ...; framework: ...` line and the
separate one does not, so the two fixtures use opposite regexes and never both match. Task
fixtures for the new-app flow match with a regex on the task heading and a word from the task,
so they never shadow the to-do app fixtures (`todo_t1_models`, ...), which sort after them.

## Demo fixtures (M08)

`demo_*.yaml` serve two requests on `fixtures/repos/python_fastapi` (select
`LLM_PROVIDER=mock_demo` for realistic latency):

- **"Add leave summary: ..."** (`demo_summary*`): the first developer answer is wrong on purpose
  (an empty store gives `{}`), QA's criteria test fails at the integration check, a bug ticket
  appears, the fix loop runs once and `developer/demo_summary_fix` repairs it: the **fix-loop
  round trip**. The run is `done`, pass rate 100%.
- **"Add a leave calendar: ..."** (`demo_calendar*`): the answer returns plain text instead of
  `text/calendar`; the fix changes nothing that matters, the same failure repeats and the task is
  **parked**. Nothing could be merged, so the run is `failed`, the delivery is labelled
  `needs_review` and `partial`, and alert 10 (pass rate 0%) asks what to do.
