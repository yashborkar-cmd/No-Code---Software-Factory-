# M03 Project onboarding: plan

## Approach

Sources and fingerprint first (testable with local folders and a local bare git repo), then detection on top of M02's registry, then the index and locator (biggest piece), then outline, database analysis, baseline, cache.

## Files

```
factory/onboarding/__init__.py     onboard()
factory/onboarding/sources.py      clone_github, copy_local, init_new, copy_workspace
factory/onboarding/fingerprint.py
factory/onboarding/detect.py       framework + commands on top of LanguageRegistry
factory/onboarding/index.py        tree-sitter indexing, routes, locate, read_snippet
factory/onboarding/outline.py
factory/onboarding/database/__init__.py   analyse_database()
factory/onboarding/database/sqlite_file.py
factory/onboarding/database/schema_files.py   SQL DDL, SQLAlchemy, Django, Prisma, TypeORM, JPA, EF
factory/onboarding/database/live.py           SQLAlchemy inspect, read-only (flag)
factory/onboarding/database/digest.py
factory/onboarding/baseline.py
templates/fastapi_sqlite/          (owned here: the new-project template; see below)
fixtures/repos/{python_fastapi,node_express,java_spring,csharp_aspnet}/
tests/unit/m03/
```

## The new-project template (`templates/fastapi_sqlite/`)

FastAPI app with `app/main.py` (includes `/health`), `app/db.py` (SQLite via `sqlite3` or SQLAlchemy), `app/routers/`, `app/models.py`, `static/index.html`, `tests/conftest.py` (TestClient, temporary database), `pyproject.toml` or `requirements.txt`, `Dockerfile`, `README.md` skeleton with placeholders, `.gitattributes` forcing LF. It must pass its own tests and start as a preview unchanged.

## Dependencies

`tree-sitter` plus language grammars (`tree-sitter-python`, `tree-sitter-javascript`, `tree-sitter-typescript`, `tree-sitter-java`, `tree-sitter-c-sharp`), `sqlalchemy` (live database and SQLAlchemy model parsing), `psycopg[binary]` and `pymysql` (live, flag only). Git via the `git` command line (subprocess), not a Python git library.

## Design notes

- Clone with the token passed as `-c http.extraHeader="Authorization: Basic <base64>"`, scrubbed from any error text.
- Copy with `shutil.copytree(ignore=...)`; on Windows handle long paths.
- Index cost: skip files over 200 KB and generated folders; parse lazily per file; cache by fingerprint.
- Route detection: small per-framework tree-sitter queries.
- Schema file parsing is best effort; record what source each table came from.

## Test approach

Fixture repositories under `fixtures/repos/`. Git tests use a local bare repository with `file://`. Live database test is docker-marked. Baseline tests use a fake `SandboxClient`.
