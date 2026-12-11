# CLAUDE.md: AI Software Factory

A web application that turns a plain-language software request into tested, working code, fully automatically. Agents work tickets on a Jira-style board per project. Built for a hackathon: the competition's LLM API is unknown until competition day.

Read before any work:

1. [`docs/architecture.md`](docs/architecture.md): the agreed design and every locked decision.
2. [`specs/README.md`](specs/README.md): the module index, dependencies and build order.
3. The `specification.md`, `plan.md` and `tasks.md` of the module you are working on.

## How to work: spec-driven development

Every chat works on **one module**. The module's `specification.md` is the contract.

1. Read the module's three spec files and the M00 contracts (`specs/00-foundation/specification.md`).
2. Pick the next unticked task in `tasks.md`. Work in task order unless the plan says otherwise.
3. Write the test first when the behaviour is clear, then the code.
4. Run the module's tests. A task is done only when its tests pass.
5. Tick the task in `tasks.md` and note the test that proves it.
6. When every task is ticked and tests pass, update the status table in `specs/README.md`.

Never claim something works without running its tests. If a test is skipped or failing, say so in `tasks.md`.

### Changing a contract

Shared contracts live in `factory/schemas/` and the interfaces in `factory/core/interfaces.py`. They are owned by M00.

- Do not change a shared contract silently from another module.
- If a module needs a change, add it to "Contract change requests" at the bottom of `specs/00-foundation/tasks.md`, make the smallest backward-compatible change (add optional fields, never rename or remove), update `specs/00-foundation/specification.md`, and run the whole test suite.
- Inside your own module, change anything you like as long as its specification still holds.

## Golden rules (do not break)

1. **No hard-coded provider.** No model name, endpoint, API key or provider SDK in code. Every LLM call goes through `factory/llm/gateway.py`. Provider details live in `config/providers/*.yaml`.
2. **Deterministic first.** Do not use an LLM for anything code can do: classification rules, planning splits, test runs, lint, parsing, ticket updates, status changes.
3. **Agents never call each other and never write to the board.** Agents return typed output. Only the orchestrator (LangGraph) moves work; only the ticket service writes tickets.
4. **Status changes come from events and test results**, never from an LLM saying it is done.
5. **Generated code is untrusted.** It runs only in the sandbox (Docker, no network, resource limits). Only `factory/sandbox/broker.py` talks to Docker.
6. **Nothing irreversible.** Never deploy to production, merge into a real repository, force-push, or apply migrations to a real database. The original project folder or repository is never modified, except by the explicit, opt-in write-back and branch-push features.
7. **Never invent measurements.** Token counts and costs are `provider`, `estimated` or `unknown`, and labelled as such everywhere. Unknown cost is `None`, never `0`.
8. **No secrets in code, logs or prompts.** Credentials come from environment variables. All sensitive-data detection goes through `factory/core/redaction.py` (never a second, local regex). Nothing unredacted reaches the LLM: the gateway redacts every prompt. Store only the kind, location and fingerprint of a secret, never its value. Wrap user and repository content as data in prompts (`context.as_data`).
9. **Humans are alerted only for alerts 4, 7 and 10** (provider failure, high-impact ambiguity, low pass rate at delivery). Everything else is handled by agents with a safe default.
10. **Do not assume API features.** No reliance on function calling, JSON mode or streaming. Structured output is parsed tolerantly, with at most one repair call.

## Repository layout

```
CLAUDE.md                 this file
docs/architecture.md      design summary and locked decisions
specs/                    one folder per module: specification.md, plan.md, tasks.md
config/                   policy.yaml, models.yaml, providers/*.yaml
factory/
  core/                   settings, policy loader, logging, errors, ids, interfaces (M00)
  schemas/                Pydantic contracts shared by all modules (M00)
  storage/                SQLite database, migrations, repositories (M00)
  llm/                    gateway, providers, parsing, cache, budget, usage (M01)
  sandbox/                broker, runners, language profiles, JUnit parser, previews (M02)
  onboarding/             sources, detection, code index, database analysis, baseline (M03)
  agents/                 the seven agents and their prompts (M04)
  orchestration/          LangGraph graph, ticket service, ledger, merge queue, alerts, worker (M05)
  web/                    FastAPI app, Jinja templates, HTMX, SSE (M06)
  delivery/               report, zip, GitHub branch and PR, write-back, notifications (M07)
templates/                project templates for new apps (fastapi_sqlite)
fixtures/                 mock LLM responses, sample repositories, sample test reports
data/                     runtime: SQLite, checkpoints, deliveries, recordings, benchmarks (git-ignored)
docker/                   Dockerfiles for factory services
benchmarks/               benchmark tasks and the strategy comparison runner (M08)
scripts/                  probe_provider.py, demo helpers (M01, M08)
tests/                    unit/<module>, integration/, workflow/
workspaces/               runtime project copies (git-ignored)
```

## Stack

Python 3.11+, LangGraph (with the SQLite checkpointer), Pydantic v2, pydantic-settings, FastAPI, Jinja2, HTMX, SortableJS, httpx, SQLite (standard `sqlite3` or SQLAlchemy Core), Docker SDK for Python, tree-sitter, pytest. **No LangChain.** Add a dependency only when the module's plan names it.

## Coding standards

- Type hints everywhere; Pydantic models at every module boundary.
- Small modules with one responsibility. No file over about 400 lines.
- Async only where I/O needs it (HTTP, LLM calls, SSE). Keep domain logic synchronous and testable.
- Errors: raise the typed errors in `factory/core/errors.py`; never swallow exceptions silently.
- Logging: standard `logging` through `factory/core/logging.py`; structured key=value fields: `run_id`, `ticket_key`, `agent`.
- Prompts live as files in `factory/agents/prompts/`, versioned (`version:` header). The version is part of the cache key.
- Paths: always resolve through `factory/core/paths.py`, which refuses anything outside the allowed roots.
- Windows and Linux both supported: use `pathlib`, write files with LF line endings.

## Testing

- `pytest` for everything. Unit tests in `tests/unit/<module>/`, cross-module tests in `tests/integration/`, full graph runs in `tests/workflow/`.
- Every test runs on the **mock provider**; no test calls a real LLM or the network.
- Tests that need Docker are marked `@pytest.mark.docker` and skipped with a clear reason when Docker is unavailable.
- Each acceptance criterion in a module's specification has at least one test, named after it (for example `test_ac_m01_03_retry_on_rate_limit`).

## Feature flags

Every demo extra (bisect, model routing, record and replay, live databases, Java and C# profiles, GitHub pull requests, write-back, SSE, drag and drop, notifications, strategy comparison page) has a flag under `features:` in `config/policy.yaml`. The core flow must work with all flags off.

## Commands

Real commands (M00). Run from the repository root.

```
python -m venv .venv                     create the virtual environment (once)
.venv\Scripts\activate                   activate on Windows (source .venv/bin/activate on Linux)
pip install -e ".[dev]"                  install (add ",live" for the live-database drivers)
pytest                                   all tests
pytest -m "not docker"                   tests without Docker
pytest tests/unit/m00                    one module's unit tests
ruff check factory tests                 lint
python -m factory.storage.migrate        create or upgrade data/factory.db
python scripts/seed_demo.py              seed the demo project and board (LM-1 to LM-10)
```

Added by later modules once the tooling exists:

```
python -m factory.web                    start the web app (M06)
python -m factory.orchestration.worker   start the worker (M05)
python scripts/probe_provider.py         check the competition API (M01)
docker compose up                        full stack (M08)
```

## Git

- One branch per module: `module/m01-llm-gateway`, and so on. Small commits, each with passing tests.
- Commit messages: `M01: add retry with backoff (T01-05)`.
- Never commit `.env`, workspaces, databases or recorded API responses that contain keys.
