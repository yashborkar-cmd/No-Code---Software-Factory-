# M03 Project onboarding: specification

## Purpose

Turn a project source (GitHub repository, local folder or new project) into an isolated workspace and a `ProjectProfile` that every agent can use cheaply. No LLM calls.

## Scope

`factory/onboarding/`: sources, fingerprinting, language detection (via M02 registry), code index, repo outline, database analysis, baseline tests, profile cache, onboarding job entry point.

## Entry point

`onboard(project: Project, *, force: bool = False) -> ProjectProfile`, run by the worker for a `JobKind.onboard` job, and by the orchestrator at the start of an epic if the cached profile is stale. Emits progress events (`onboarding_step`) to the event log so the board shows "Cloning", "Analysing code", and so on.

## Sources (`sources.py`)

| Kind | Behaviour |
|---|---|
| `github` | `git clone --depth 1 --branch <branch>` (default branch if none) into `workspaces/<project_id>/base/`. Private repositories use `GITHUB_TOKEN` via an HTTP header or credential helper, never written into the remote URL or logs. Record the commit SHA. |
| `local` | Path must pass `is_allowed_source`. Copy into `workspaces/<project_id>/base/`, skipping `.git` internals (keep `HEAD` SHA if present), `.venv`, `venv`, `node_modules`, `bin`, `obj`, `target`, `dist`, `build`, `__pycache__`, `.env*`, and files over `limits.max_file_kb`. The original is never modified. |
| `new` | Copy `templates/fastapi_sqlite/` into `base/`. |

Limits: refuse (no human alert) sources over `limits.max_repo_files` or `limits.max_repo_mb`, with the reason recorded on the epic.

The `base/` workspace is read-only for agents. Each run copies it to `workspaces/<project_id>/runs/<run_id>/` and each task to `.../tasks/<task_id>/` (M05 owns these copies; M03 provides `copy_workspace(src, dst)` that is fast and skips heavy folders, which are restored by the install step).

## Fingerprint (`fingerprint.py`)

Commit SHA when available; otherwise sha256 over sorted (relative path, size, mtime) of included files. The profile cache key is `(project_id, fingerprint)`.

## Detection

`LanguageRegistry.detect(base)` from M02. Also detect framework (FastAPI, Flask, Django; Express, NestJS, Next.js; Spring Boot; ASP.NET Core) from manifests, the package manager, and the install, build, test and start commands. `mode`:

- `full`: a profile exists and a test command was found.
- `unverified`: a profile exists but no runnable test command.
- `analysis_only`: no enabled profile.

## Code index (`index.py`)

tree-sitter parsers for Python, JavaScript, TypeScript, Java and C#. For every source file: classes, functions and methods (name, start and end line, signature), and HTTP routes where detectable (FastAPI/Flask decorators, Express `app.get(...)`, Spring `@GetMapping`, ASP.NET `[HttpGet]`). Stored as JSON at `workspaces/<project_id>/index/<fingerprint>.json`.

`locate(index, query_terms, traceback=None, limit=5) -> list[CodeRef]` ranks symbols by keyword overlap with names, paths and route paths, and by frames in a traceback. `CodeRef`: `path`, `symbol`, `start`, `end`. `read_snippet(ref)` returns the code with a few lines of context. This is the context locator agents rely on (M04 imports it).

## Repo outline (`outline.py`)

A compact text summary of at most about 300 tokens: language and framework, top-level folders with one-line roles, entry points, routes (method + path), test layout, database tables. Deterministic from the index and profile.

## Database analysis (`database.py`)

In order, stop at the first that yields tables:

1. SQLite files in the repository (`*.db`, `*.sqlite`, `*.sqlite3`): open read-only (`mode=ro` URI), read schema with `PRAGMA`.
2. Schema files: SQL DDL (`*.sql`, Flyway, Liquibase SQL), SQLAlchemy models, Django models, Prisma schema, TypeORM/Sequelize models, JPA `@Entity`, Entity Framework `DbSet` classes. Parsed statically (AST or regex), best effort.
3. Live database (`features.live_database` and `DATABASE_URL_READONLY` set): connect with SQLAlchemy `inspect()` in a read-only transaction with a statement timeout (Postgres `SET TRANSACTION READ ONLY`, `statement_timeout`; MySQL `SET SESSION TRANSACTION READ ONLY`, `max_execution_time`). Schema only.

Never read table rows. Produce `DatabaseProfile` with `digest` like `users(id PK, email UQ, dept_id FK→departments.id)` one table per line, and `drift` when model-derived and database-derived schemas disagree.

## Baseline tests (`baseline.py`)

If `mode == full`: run the project's tests once through `SandboxClient.run_checks(levels=["contract", "acceptance"])` on `base/` and store passing and failing test ids. A failing baseline is fine; it only defines what counts as a regression.

## Secret scan (`secrets_scan.py`)

- After the copy or clone, every text file in the workspace (any source, including GitHub) is scanned with `factory.core.redaction.scan(..., location="file", path=...)`. `.env*` files that came in through a clone are scanned too, then left out of the index.
- Findings (kind, path, line, fingerprint, placeholder; never the value) are stored in `ProjectProfile.secret_findings` and an `onboarding.secrets_found` event with counts per kind.
- The workspace files are not changed, so the project still builds and tests in the sandbox, which has no network. Everything that leaves onboarding for a prompt is redacted: `read_snippet`, the outline, the symbol index text and the database digest (connection strings, default values).
- Database analysis never logs or stores a connection string with its password; `DATABASE_URL_READONLY` is shown as `postgres://user:[REDACTED]@host/db`.

## Profile cache

Store `ProjectProfile` in `project_profiles`. `onboard()` returns the cached profile when the fingerprint matches and `force` is false.

## Acceptance criteria

- **AC-M03-01** A public GitHub repository clones at a branch; the SHA is recorded; the token never appears in logs, remotes or errors (test with a fake token and a local bare repo served over file URL).
- **AC-M03-02** A local folder copy skips the excluded folders and never modifies the source (checksum before and after).
- **AC-M03-03** Paths outside allowed roots and oversized sources are refused with a reason.
- **AC-M03-04** Sample Python, Node, Java and C# repositories produce the right language, framework, commands and mode.
- **AC-M03-05** The index finds functions, classes and routes in each language's sample.
- **AC-M03-06** `locate` returns the right function for a keyword query and for a Python and a Node traceback.
- **AC-M03-07** The outline stays under 1,200 characters for the sample repositories.
- **AC-M03-08** SQLite, SQLAlchemy, Prisma and JPA samples produce correct tables, keys and digest; no row data is read (spy on queries).
- **AC-M03-09** (flag) Live Postgres analysis uses a read-only transaction and a timeout (docker-marked test with a Postgres container).
- **AC-M03-10** Baseline results are stored and reused; a second onboarding with the same fingerprint makes no sandbox call.
- **AC-M03-11** Onboarding progress events appear in the event log in order.
- **AC-M03-12** A fixture repository with a hard-coded API key in source, a password in a config file and a connection string in a schema file produces three findings with correct paths and lines; `read_snippet`, the outline and the database digest contain placeholders, never the values; the workspace files are unchanged.
