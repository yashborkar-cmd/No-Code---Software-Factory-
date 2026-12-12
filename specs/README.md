# Module index

The factory is built spec-first. Each module has three files:

- `specification.md`: what the module must do, its public interfaces, and its acceptance criteria. This is the contract.
- `plan.md`: how to build it: files, design choices, order of work, test approach.
- `tasks.md`: the checklist. Tick tasks as they are finished, with the test that proves each one.

Read [`../CLAUDE.md`](../CLAUDE.md) and [`../docs/architecture.md`](../docs/architecture.md) before starting any module.

## Modules

| ID | Module | Folder in code | Depends on | Can run in parallel with | Suggested model |
|---|---|---|---|---|---|
| M00 | [Foundation and contracts](00-foundation/specification.md) | `factory/core`, `factory/schemas`, `factory/storage` | none | none (build first) | Opus |
| M01 | [LLM gateway and providers](01-llm-gateway/specification.md) | `factory/llm` | M00 | M02, M06 | Opus |
| M02 | [Sandbox and language profiles](02-sandbox/specification.md) | `factory/sandbox` | M00 | M01, M06 | Opus |
| M03 | [Project onboarding](03-onboarding/specification.md) | `factory/onboarding` | M00, M02 | M04, M06 | Sonnet |
| M04 | [Agents](04-agents/specification.md) | `factory/agents` | M00, M01 | M03, M06 | Opus |
| M05 | [Orchestration](05-orchestration/specification.md) | `factory/orchestration` | M00 to M04 | M06, M07 | Opus |
| M06 | [Web app and board](06-web/specification.md) | `factory/web` | M00 | M01 to M05 | Sonnet |
| M07 | [Delivery and integrations](07-delivery/specification.md) | `factory/delivery` | M00, M02, M03 | M05, M06 | Sonnet |
| M08 | [Runtime, benchmarks and demo](08-runtime-demo/specification.md) | `docker/`, `benchmarks/`, `scripts/` | all | none (last) | Sonnet |

## Build order

1. **M00 first, alone.** It defines every shared contract (schemas, interfaces, storage). Nothing else starts until its contracts are merged.
2. **Then in parallel:** M01, M02, M06. M06 works against seeded database rows, not real runs.
3. **Then in parallel:** M03 (needs M02), M04 (needs M01).
4. **Then:** M05 (joins everything). M07 can run alongside.
5. **Last:** M08 (compose stack, benchmarks, demo script).

Within each module: core tasks first, then the demo extras, each behind its own feature flag in `config/policy.yaml`.

## Status

Update this table when a module's tasks are all ticked and its tests pass.

| Module | Status |
|---|---|
| M00 | Done: all 23 tasks ticked, 350 tests pass (`pytest`), clean-checkout install verified |
| M01 | Done: all 20 tasks ticked, 220 M01 tests pass (570 in total, `pytest`), mock provider and local stub only |
| M02 | Done: all 18 tasks ticked, 235 M02 tests pass (209 without Docker, 26 docker-marked run on Docker 29.10), 777 in total without Docker (`pytest -m "not docker"`); java and csharp behind their flags |
| M03 | Done: all 15 tasks ticked, 139 M03 tests (136 unit, 3 docker-marked), 935 passed and 9 skipped in total (`pytest`); tree-sitter index and live Postgres variants verified in containers because this host blocks their native extensions; `BaselineResult.passed` filled from `TestReport.passed_ids` (filled by M02) |
| M04 | Done: all 18 tasks ticked, 172 M04 tests pass (1082 passed, 35 skipped in total, `pytest`), mock provider only; the three demo flows (new app, feature, bug fix) run end to end on fixtures and their generated tests pass; `TestReport.passed_ids` added to M00 (M02 fills it, M03 reads it) |
| M05 | Done: all 21 tasks ticked, 99 M05 tests in `tests/workflow/` (97 on the mock provider with `FakeSandbox`, 2 docker-marked end-to-end runs with the real sandbox, passing), 1188 passed and 2 skipped without Docker in total (`pytest -m "not docker"`); full mock run of the new-app, feature and bug-fix routes through the worker; delivery falls back to a local report and zip until M07 lands |
| M06 | Done: all 16 tasks ticked, 126 M06 tests in `tests/unit/m06/`, 1315 passed and 1 skipped without Docker in total (`pytest -m "not docker"`); board checked at 1280 px and 390 px; native JS instead of HTMX/SortableJS (see `factory/web/static/vendor/README.md`); added `JobKind.push_branch` and `write_back`, which M07 must handle in the worker before `github_pr` or `local_writeback` is turned on |
| M07 | Done: all 9 tasks ticked, 83 M07 tests in `tests/unit/m07/` (local bare repository and mocked GitHub, Slack and SMTP; no network), 1398 passed and 1 skipped without Docker in total (`pytest -m "not docker"`); M05's `deliver` node now uses `factory.delivery.build_delivery`; the worker dispatch of `push_branch` and `write_back` and `build_deps` setting `Deps.notifier` were wired by M08 |
| M08 | Done: all 13 tasks ticked, about 83 M08 tests (`tests/integration/m08/`, `tests/unit/m02/test_compose_support.py`, `tests/unit/m07/test_wiring.py`, plus small ones in M00, M02, M06), 1476 passed and 3 skipped without Docker in total (`pytest -m "not docker"`, run in the `dev` image because this host blocks langgraph's native `meteorjson`); Docker-marked M02, M03 and M08 tests pass on the host with the compose stack down; the two Docker-marked M05 end-to-end tests could not be run on this host. Full rehearsal on the mock provider with the real sandbox: `docker compose up`, the demo script (about 2.5 min), bug fix and new app all done (log in `specs/08-runtime-demo/tasks.md`). Integration gaps closed: the worker dispatches `push_branch` and `write_back` and fails unknown job kinds, `build_deps` sets the notifier and uses the broker when `FACTORY_BROKER_URL` is set; `github_pr`, `local_writeback` and `notifications` are proven end to end with mocked transports. Fixes in other modules (each noted in that module's tasks.md): empty `.env` values (M00), broker volume mounts, proxy environment, reaper endpoint and race, preview health check (M02), delivery report parsing (M06) |
