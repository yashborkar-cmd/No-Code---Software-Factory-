# M00 Foundation and contracts: tasks

Tick each task when its tests pass. Note the proving test after the task.

## Skeleton

- [x] T00-01 `pyproject.toml`, `.gitignore`, `.env.example`, package folders, pytest config (markers `docker`, `network`) (AC-M00-01). Proved by `tests/unit/m00/test_skeleton.py` (all `test_ac_m00_01_*`). Decision: later modules' deps are in `dependencies` with a comment per module; the live-database drivers (psycopg, pymysql) are in a `[live]` extra because they are needed only behind the `live_database` flag.
- [x] T00-02 `config/policy.yaml`, `config/models.yaml`, `config/providers/mock.yaml` with all sections and defaults. Proved by `tests/unit/m00/test_config_files.py`. Decision: the `redaction` section is added in T00-20; complexity thresholds are named `classifier.complexity.*` (words, entities, integrations, repo size) for M04 to use
- [x] T00-03 Add the Commands section to `CLAUDE.md` with the real commands. Documentation only, no unit test. The migrate and seed commands are run for real in T00-13 and T00-19; commands owned by later modules are listed separately

## Core

- [x] T00-04 `errors.py` with the full hierarchy. Proved by `tests/unit/m00/test_errors.py`
- [x] T00-05 `settings.py` with secrets as `SecretStr` (AC-M00-04). Proved by `tests/unit/m00/test_settings.py` (`test_ac_m00_04_*`). Decisions: `FACTORY_ALLOWED_ROOTS` is kept as a string and parsed by the `allowed_roots` property; added `FACTORY_CONFIG_DIR` (default `./config`) so tests and services can point at another config folder; `SLACK_WEBHOOK_URL`, `ALERT_EMAIL_SMTP_PASSWORD` and `DATABASE_URL_READONLY` are also `SecretStr`; `secret_values()` feeds the redactor
- [x] T00-06 `logging.py` with redacting filter (AC-M00-04). Proved by `tests/unit/m00/test_logging.py` (`test_ac_m00_04_*`). The filter sits on the handler and redacts message, exception text and fields; until T00-23 it replaces only the known secret-setting values
- [x] T00-07 `policy.py`: model, loader, hot reload, last-known-good (AC-M00-03). Proved by `tests/unit/m00/test_policy.py` (`test_ac_m00_03_*`). `schemas/common.py` enums were created here because the policy model uses them. Decision: `ValidationLevel.import_` is the Python name for the value `import` (keyword)
- [x] T00-08 `paths.py`: `safe_join`, `is_allowed_source`, workspace helpers (AC-M00-05). Proved by `tests/unit/m00/test_paths.py` (`test_ac_m00_05_*`; on Windows without symlink privilege the escape test uses a directory junction). Decisions: any `..` component is rejected, even one that stays inside the root; with `FACTORY_ALLOWED_ROOTS` empty no local folder is an allowed source (most restrictive default), and the data and workspaces folders never are; ids used as path segments must match `[A-Za-z0-9_-]{1,64}`
- [x] T00-09 `ids.py`. Proved by `tests/unit/m00/test_ids.py`

## Contracts

- [x] T00-10 All schema files with exact fields; JSON round-trip tests (AC-M00-02). Proved by `tests/unit/m00/test_schemas.py` (`test_ac_m00_02_*`: exact field names, enum values, JSON round trip, extra fields forbidden). Decisions: all timestamps are `AwareDatetime` (naive rejected); `ProjectSource` requires `url` for github and `path` for local; `Project.key`, ticket keys and `FileBlock`/`EditBlock` paths are validated; `TestReport`/`TestFailure` set `__test__ = False`; pytest now uses `--import-mode=importlib` so test files with the same name in different module folders do not clash. `security.py` follows in T00-20
- [x] T00-11 `interfaces.py`: Protocols, `PreviewHandle`, `AgentContext`. Proved by `tests/unit/m00/test_interfaces.py`. Decision: the Protocols are `runtime_checkable`; `AgentContext` is a Pydantic model that checks `gateway` against `LLMGateway`

## Storage

- [x] T00-12 `db.py` connection helper (WAL, foreign keys, transactions). Proved by `tests/unit/m00/test_db.py`. Decision: autocommit connections with explicit `transaction()`; a nested `transaction()` joins the outer one so repositories can share it
- [x] T00-13 Migration runner and `001_initial.sql` (AC-M00-06). Proved by `tests/unit/m00/test_migrate.py` (`test_ac_m00_06_*`, including two threads migrating at once); `python -m factory.storage.migrate` run by hand. Decisions: extra `project_counters` table for key allocation; `usage_records.run_id` has no foreign key so usage can be recorded without a run (probe script, gateway tests); each migration runs under `BEGIN IMMEDIATE` and re-checks the version
- [x] T00-14 Project, profile and run repositories. Proved by `tests/unit/m00/test_repos_projects_runs.py`. Profiles are stored whole as JSON, one per (project, fingerprint); `get_profile` without a fingerprint returns the latest
- [x] T00-15 Ticket repository with atomic key allocation, links, comments (AC-M00-07). Proved by `tests/unit/m00/test_repo_tickets.py` (`test_ac_m00_07_*`: 2 threads x 50 keys give LM-1..LM-100 with no duplicates). Decisions: `create` checks the key prefix matches the project; read-modify-write methods use `BEGIN IMMEDIATE`; `update()` only changes plain fields (status, ledger and markers have their own methods); repeated links are ignored
- [x] T00-16 Event log written in the same transaction as ticket writes (AC-M00-09). Proved by `tests/unit/m00/test_event_log.py` (`test_ac_m00_09_*`, including a failing event append rolling back the ticket write). Also pinned the ruff rule set in `pyproject.toml` (RUF012 ignored for Pydantic defaults) and fixed the lint findings in earlier M00 files
- [x] T00-17 Job queue with atomic claim and stale-lock reclaim (AC-M00-08). Proved by `tests/unit/m00/test_job_queue.py` (`test_ac_m00_08_*`: 4 threads claim 40 jobs, each exactly once; stale lock reclaimed and the old worker can no longer complete it). Decisions: `claim(worker_id, stale_after_s=600, kinds=None)`, the worker passes the stall timeout from policy; `heartbeat`, `complete` and `fail(requeue=...)` succeed only for the worker holding the lock
- [x] T00-18 Alert, usage, cache and delivery repositories; `None` cost stays `None` (AC-M00-10). Proved by `tests/unit/m00/test_repos_misc.py` (`test_ac_m00_10_*` for usage, ticket and delivery; plus alert, cache, delivery and preview tests). Decisions: `UsageRepo.totals()` returns `None` for a sum when any part is unknown (cache hits excluded); answers must be one of the alert options; added a small `PreviewRepo` for the `previews` table (M02 records previews there)

## Seed

- [x] T00-19 `scripts/seed_demo.py` (AC-M00-11). Proved by `tests/unit/m00/test_seed_demo.py` (`test_ac_m00_11_*`, including running the script twice and with `--reset`); `python scripts/seed_demo.py` run by hand. Decisions: fixed ids `demo-leave` and `demo-run-1`; the run is `waiting_human` because of the open alert 7; re-running skips unless `--reset`

## Sensitive-data guard

- [x] T00-20 `schemas/security.py`, the `redaction` policy section, optional fields `ProjectProfile.secret_findings` and `UsageRecord.redactions` (AC-M00-02). Proved by `tests/unit/m00/test_security_schemas.py` (`test_ac_m00_02_security_*`, old data without the new fields still validates) and the updated `test_schemas.py`. Decisions: migration `002_usage_redactions.sql` adds the `usage_records.redactions` column; `SecretFinding.location` stays a plain `str` as specified (the logging filter uses `log`); the fingerprint must be 12 hex characters and the placeholder must look like `[REDACTED:kind_n]`; each `extra_patterns` entry is a regex reported as `custom`, and a named group `(?P<secret>...)` limits the replacement to that group; the `redaction` section is optional, and its regexes are checked when the policy loads
- [x] T00-21 `fixtures/redaction/secrets/` (one sample per kind, fake values only) and `fixtures/redaction/clean/`. Proved by `tests/unit/m00/test_redaction_fixtures.py` (every `SecretKind` covered, each listed secret occurs in its text). Format: one YAML file per sample (`kind`, `text`, `secrets`, optional `policy` overrides), see `fixtures/redaction/README.md`; `api_key` has one sample per built-in provider prefix. All values are fake
- [x] T00-22 `core/redaction.py`: `scan`, `redact`, stable mapping, entropy check, allow patterns (AC-M00-12, AC-M00-13). Proved by `tests/unit/m00/test_redaction.py` (`test_ac_m00_12_*` over every secret and clean fixture, `test_ac_m00_13_stable_mapping_across_calls`, plus entropy, allow and extra patterns, PII switch, references, idempotence). Decisions: assignments to password names flag any real literal of at least `min_secret_len` (kind `password`); secret, token and key names flag a literal only when its entropy reaches `entropy_threshold` (`high_entropy`) or it mixes letters and digits (`api_key`), so code such as `token_source = "provider"` is not flagged; unquoted code expressions and `x = other_variable` are not literals; connection strings redact only the password; PEM blocks keep their BEGIN/END lines; secret-setting values shorter than `min_secret_len` are not searched; one finding per occurrence; earlier detectors win on overlap
- [x] T00-23 Logging filter calls `redact` (AC-M00-04). Proved by `tests/unit/m00/test_logging.py` (`test_ac_m00_04_filter_uses_redactor_patterns`, `..._settings_key_redacted_by_default`, `..._redactor_failure_withholds_text`). Decision: the filter fails closed: if `redact` raises, the text is replaced by a "withheld" notice

## Done when

- [x] All AC-M00 tests pass; `specs/README.md` status updated. 350 passed, 0 skipped, on Windows with Python 3.14.11; fresh clone + `pip install -e ".[dev]"` + `pytest` verified; `ruff check` clean. Every AC-M00-01 to AC-M00-13 has at least one `test_ac_m00_NN_*` test. Not run on Linux yet; the symlink-escape test uses a directory junction on Windows without symlink privilege

## Contract change requests

Other modules add requests here (module, change, reason). M00 owner applies them backward-compatibly.

| Module | Requested change | Reason | Status |
|---|---|---|---|
| M02 | Add optional `TestReport.install_network: Literal["none", "proxy", "open"] \| None = None` | M02 specification: when the allowlist proxy is missing, the install uses the open bridge network and "the report records `install_network: \"open\"`"; `TestReport` forbids extra fields | Applied (backward-compatible: old reports without the field still validate; `test_schemas.py` field list updated; full suite run) |
| M03 | Add optional `TestReport.passed_ids: list[str] = []` (filled by M02 from the JUnit cases it already parses) | M03 specification: the baseline stores "passing and failing test ids", but `TestReport` only carries the passing count; until then `BaselineResult.passed` stays empty (failed and errored ids are enough to detect regressions) | Applied by M04 as an M00 change (optional field, default empty; old reports still validate; `test_schemas.py` field list and a round-trip test updated; full suite run). Filled by M02: `Ladder.run` sets it to the ids of the passing JUnit cases, same format as `TestFailure.test_id` (`tests/unit/m02/test_ladder.py::test_passed_ids_*`). Read by M03: `to_baseline` fills `BaselineResult.passed` from it (`tests/unit/m03/test_baseline.py::test_baseline_passed_*`). Closed |
