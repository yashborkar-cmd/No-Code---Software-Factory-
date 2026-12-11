# M00 Foundation and contracts: plan

## Approach

Contracts first, then storage, then the seed script. Everything else in the project imports from here, so keep it stable, small and boring: no business logic.

## Files

```
pyproject.toml            package "factory"; deps + [dev] extras; pytest config with markers "docker", "network"
.gitignore                .env, data/, workspaces/, recordings/, __pycache__, .venv
.env.example              every variable from the specification, empty secrets
config/policy.yaml        all sections with defaults from the specification
config/models.yaml        model tiers (cheap, strong) mapped to names; prices nullable
config/providers/mock.yaml
factory/__init__.py
factory/core/settings.py  pydantic-settings Settings; SecretStr for keys
factory/core/policy.py    Policy model, PolicyStore (mtime reload, last-known-good)
factory/core/logging.py   setup_logging(), RedactingFilter, key=value formatter
factory/core/errors.py
factory/core/ids.py       new_id() (uuid4 hex), project key validation
factory/core/paths.py     safe_join, is_allowed_source, workspace_dir(project_id, run_id=None)
factory/core/interfaces.py Protocols + PreviewHandle + AgentContext
factory/schemas/{common,project,specs,plan,code,reports,llm,tickets,alerts,runs}.py
factory/schemas/__init__.py   re-export everything
factory/storage/db.py     connect() with WAL, foreign keys, row factory; transaction() context manager
factory/storage/migrations/001_initial.sql
factory/storage/migrate.py
factory/storage/repos/{projects,tickets,runs,jobs,events,alerts,usage,cache,deliveries}.py
scripts/seed_demo.py
tests/unit/m00/...
```

## Dependencies

Runtime: `pydantic>=2.6`, `pydantic-settings`, `pyyaml`. Dev: `pytest`, `pytest-asyncio`, `ruff`. Later modules add their own (httpx, langgraph, fastapi, docker, tree-sitter...). Put all of them in `pyproject.toml` with a comment naming the module that needs them, so a single install works.

## Design notes

- Use the standard `sqlite3` module with a thin helper rather than an ORM; JSON columns via `json.dumps`. Keep SQL in the repos.
- Timestamps: timezone-aware UTC `datetime`, stored as ISO strings.
- `TicketRepo` writes and `EventLog.append` share one connection and transaction: pass the connection explicitly.
- Key allocation: a `project_counters` row per project, updated with `UPDATE ... RETURNING` (SQLite 3.35+) inside `BEGIN IMMEDIATE`.
- Job claim: `BEGIN IMMEDIATE`, select oldest queued (or running with stale `updated_at`), update to running with `locked_by`, commit.
- Policy reload: check file mtime at most once per second; validate into a new `Policy`; swap only on success.
- Seed data should look like the "Leave management" board from the design document (keys LM-1 to LM-10), so screenshots for M06 are realistic.

## Test approach

Pure unit tests with a temporary directory and temporary database per test (fixture `tmp_db`). Concurrency tests use two threads with separate connections. No network, no Docker.
