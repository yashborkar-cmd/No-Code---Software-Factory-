# M03 Project onboarding: tasks

## Sources

- [x] T03-01 `templates/fastapi_sqlite/` passes its own tests. Proved by `tests/unit/m03/test_template.py` (`test_template_passes_its_own_tests` runs the template's pytest in a copy: 4 passed; LF endings; detected as python with `app.main:app`) and `tests/integration/m03/test_template_preview.py` (docker: starts as a preview, `/health`, `/docs`, `/` answer). Decisions: database via stdlib `sqlite3` (`DATABASE_PATH`, default `data/app.db`), tables listed in `app/db.py` `SCHEMA`; placeholders `{{APP_NAME}}`, `{{APP_DESCRIPTION}}`, `{{ENDPOINTS}}` in the README and page
- [x] T03-02 GitHub clone with branch, SHA, token handling (AC-M03-01). Proved by `tests/unit/m03/test_sources_github.py` (`test_ac_m03_01_*`: local bare repository over `file://`, default and named branch, shallow, SHA recorded; fake token absent from the remote, `.git`, logs and errors; header sent through `GIT_CONFIG_*` environment, never argv). Decisions: the token travels as `http.extraHeader` in `GIT_CONFIG_*` environment variables (not `-c`, which would put it in the process list) and only to github.com; only `https` and `file` URLs, no credentials in the URL; clone runs with `core.symlinks=false`, no hooks, no submodules, no credential prompts; errors are scrubbed of the token and redacted
- [x] T03-03 Local copy with exclusions; source unchanged (AC-M03-02). Proved by `tests/unit/m03/test_sources_local.py` (`test_ac_m03_02_*`: excluded folders, `.env*` files and files over `max_file_kb` are skipped; checksums and mtimes of the source are equal before and after two copies; links and junctions are not followed). Decisions: the source is only read (`copy2` per file, no git command is run on it; the HEAD SHA is read from `.git` files); the factory's own workspaces and data folders are never entered; long Windows paths use the `\\?\` form
- [x] T03-04 Allowed-roots and size limits (AC-M03-03). Proved by `tests/unit/m03/test_sources_local.py` (`test_ac_m03_03_*`: outside the allowed roots, no roots configured, missing folder, too many files, too large, oversized clone removed). Decision: refusals raise `SourceRefused(reason, detail)` (a `FactoryError`) with a reason code (`not_allowed`, `not_found`, `too_many_files`, `too_large`, `bad_url`, `bad_branch`) for the epic; limits are checked before copying for local folders and right after cloning for GitHub
- [x] T03-05 Fingerprint and `copy_workspace`. Proved by `tests/unit/m03/test_fingerprint.py` (SHA wins; content hash stable, sensitive to content and mtime, blind to excluded folders; `copy_workspace` skips `node_modules`, `.venv`, `.factory`, `__pycache__`, `.git` and refuses an existing destination). Decision: local folders are fingerprinted by content hash even when they have a `.git` HEAD, because a working folder may hold uncommitted edits; the SHA is used for GitHub clones

## Analysis

- [x] T03-06 Fixture repositories for Python, Node, Java, C#. Proved by `tests/unit/m03/test_fixture_repos.py` (each sample detected by M02's registry; the Python sample passes its own tests; LF endings). Samples in `fixtures/repos/`: `python_fastapi`, `node_express` (JavaScript and TypeScript, Prisma), `java_spring` (Maven, JPA), `csharp_aspnet` (EF Core), plus `secrets_repo` with three fake secrets for T03-12a. SQLite database files are created by the tests, not committed
- [x] T03-07 Framework, command and mode detection (AC-M03-04). Proved by `tests/unit/m03/test_detect.py` (`test_ac_m03_04_*` for the Python, Node, Java and C# samples: language, framework, package manager, install, build, test and start commands, entry points and mode; flagged-off Java and C# are `analysis_only`; no tests or the npm default test script give `unverified`; Flask, Django, NestJS, Next.js). Decisions: commands are rendered by M02's `CommandBuilder` for a `/work` sh target and are descriptive only (M02 rebuilds what it runs from the profile); "a test command was found" means the profile has a test command and the project has tests (Python `test_*.py`/`*_test.py`, a real npm `test` script, Java `src/test`, a .NET test project); a profile id that is not a `LanguageId` is reported as `unknown`
- [ ] T03-08 tree-sitter index for five languages, with routes (AC-M03-05)
- [ ] T03-09 `locate` and `read_snippet` (AC-M03-06)
- [ ] T03-10 Repo outline (AC-M03-07)
- [ ] T03-11 Database: SQLite file and schema files, digest, drift (AC-M03-08)
- [ ] T03-12 Baseline tests via `SandboxClient` (AC-M03-10)
- [ ] T03-12a Secret scan of the workspace, findings on the profile, redacted snippets, outline and digest (AC-M03-12)
- [ ] T03-13 Profile cache and `onboard()` entry point with progress events (AC-M03-10, AC-M03-11)

## Flagged extras

- [ ] T03-14 Live Postgres and MySQL read-only analysis (`features.live_database`) (AC-M03-09)

## Done when

- [ ] All AC-M03 tests pass; `specs/README.md` status updated
