# M00 Foundation and contracts: specification

## Purpose

Provide the project skeleton, configuration, shared data contracts, interfaces and storage that every other module builds on. M00 owns these contracts; other modules may only request changes (see CLAUDE.md, "Changing a contract").

## Scope

- Project skeleton: `pyproject.toml`, `.gitignore`, `.env.example`, `config/` files, test setup.
- `factory/core/`: settings, policy loader, logging with redaction, errors, ids, safe paths, interfaces.
- `factory/schemas/`: all shared Pydantic models.
- `factory/storage/`: SQLite database, migrations, repositories, job queue, event log.
- `scripts/seed_demo.py`: seeds a realistic project, epic and tickets so M06 can build the board before the real flow exists.

Out of scope: LLM calls, Docker, LangGraph, web pages.

## Configuration

### Environment (`factory/core/settings.py`, pydantic-settings)

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `mock` | Provider config name in `config/providers/` |
| `LLM_API_KEY` | none | Secret; never logged |
| `GITHUB_TOKEN` | none | Read-only clone, optional branch push |
| `FACTORY_DATA_DIR` | `./data` | SQLite file and recordings |
| `FACTORY_WORKSPACES_DIR` | `./workspaces` | Project copies |
| `FACTORY_ALLOWED_ROOTS` | empty | Extra folders local projects may be read from (separator `;`) |
| `FACTORY_BROKER_URL` | unset | Sandbox broker address for the worker and reaper (compose: `http://broker:8765`); unset uses the local sandbox |
| `AUTH_MODE` | `none` | `none` or `potato` (later) |
| `SLACK_WEBHOOK_URL`, `ALERT_EMAIL_*` | none | Notifications (M07) |
| `DATABASE_URL_READONLY` | none | Optional live database for analysis (M03) |

### Policy file (`config/policy.yaml`, `factory/core/policy.py`)

One YAML file, validated by a Pydantic `Policy` model. Sections:

- `budgets`: presets `lean`, `balanced`, `thorough`, each with `max_tokens`, `max_cost_usd` (nullable), `max_seconds`, `max_calls`, `max_retries_per_task`, `llm_review` (bool), `model_tier_default`.
- `concurrency`: `max_epics`, `max_tasks_per_epic`, `max_sandboxes`, `max_previews`, `max_llm_in_flight`.
- `timeouts`: `llm_read_s`, `llm_call_s`, `sandbox_stall_s`, `sandbox_total_s`, `preview_ttl_s`.
- `retries`: `fix_loop_max` (2), `repair_calls` (1), `provider_max_attempts`, `backoff_base_s`, `backoff_max_s`.
- `alerts`: `pass_rate_threshold` (0.8), `deadline_s` per alert kind.
- `limits`: `max_repo_files`, `max_repo_mb`, `max_file_kb`.
- `agents`: per agent `max_tokens` and `timeout_s` (`classifier`, `analyst`, `architect`, `spec_combined`, `planner`, `developer`, `developer_fix`, `qa`, `reviewer`).
- `classifier`: `min_confidence` (0.7), complexity thresholds.
- `routes`: per `Route`, the agents to run, parallel groups and validation levels.
- `redaction`: `pii` (bool, default false: also mask emails and phone numbers), `entropy_threshold` (4.0), `min_secret_len` (8), `extra_patterns: list[str]` (named regexes added to the built-ins), `allow_patterns: list[str]` (regexes for known false positives). Redaction itself is always on; it is core, not a feature flag.
- `features`: one boolean per demo extra: `bisect`, `model_routing`, `record_replay`, `live_database`, `java_profile`, `csharp_profile`, `github_pr`, `local_writeback`, `sse`, `drag_drop`, `notifications`, `strategy_comparison`.

Hot reload: `PolicyStore.get()` re-reads the file when its modification time changes. An invalid file is logged and the last valid policy is kept.

## Shared schemas (`factory/schemas/`)

All models are Pydantic v2, `model_config = ConfigDict(extra="forbid")` unless noted. Field lists below are the contract; names are exact.

### `common.py`

- `TaskType`: `new_app`, `feature`, `bug_fix`, `refactor`
- `Complexity`: `simple`, `medium`, `complex`
- `Route`: `bug_fix`, `feature`, `new_app`, `analysis_only`
- `AgentName`: `classifier`, `analyst`, `architect`, `planner`, `developer`, `qa`, `reviewer`
- `TokenSource`: `provider`, `estimated`, `unknown`
- `CostSource`: `configured_price`, `unknown`
- `Severity`: `P0`, `P1`, `P2`
- `BudgetPreset`: `lean`, `balanced`, `thorough`
- `Strategy`: `sequential`, `adaptive`, `parallel`
- `ValidationLevel`: `compile`, `import`, `lint`, `contract`, `acceptance`, `preview`

### `project.py`

- `SourceKind`: `github`, `local`, `new`
- `ProjectSource`: `kind`, `url: str | None`, `branch: str | None`, `path: str | None`
- `Project`: `id: str`, `key: str` (2–5 capital letters, ticket prefix), `name`, `source: ProjectSource`, `created_at`
- `LanguageId`: `python`, `node`, `java`, `csharp`, `unknown`
- `ProjectMode`: `full`, `unverified`, `analysis_only`
- `Column`: `name`, `type`, `nullable: bool`, `unique: bool = False`
- `ForeignKey`: `column`, `ref_table`, `ref_column`
- `Table`: `name`, `columns: list[Column]`, `primary_key: list[str]`, `foreign_keys: list[ForeignKey] = []`, `indexes: list[str] = []`
- `DatabaseProfile`: `engine: str`, `source: Literal["sqlite_file", "schema_files", "live"]`, `tables: list[Table]`, `drift: list[str] = []`, `digest: str` (compact text for prompts)
- `BaselineResult`: `passed: list[str]`, `failed: list[str]`, `errored: list[str]`, `duration_s: float`
- `ProjectProfile`: `project_id`, `fingerprint` (commit SHA or content hash), `language: LanguageId`, `framework: str | None`, `package_manager: str | None`, `install_command`, `build_command`, `test_command`, `start_command` (all `str | None`), `entry_points: list[str]`, `file_count: int`, `outline: str` (about 300 tokens), `symbol_index_path: str`, `database: DatabaseProfile | None`, `baseline: BaselineResult | None`, `mode: ProjectMode`, `created_at`

### `specs.py`

- `Requirement`: `id` (`FR-1`, `NFR-1`), `text`
- `AcceptanceCriterion`: `id` (`AC-1`), `story_id: str | None`, `given`, `when`, `then`
- `UserStory`: `id` (`US-1`), `as_a`, `i_want`, `so_that`, `criteria_ids: list[str]`
- `ClarifyingQuestion`: `text`, `blocking: bool`, `impact: Literal["low", "high"]`, `default_answer: str`
- `RequirementsSpec`: `problem`, `functional: list[Requirement]`, `non_functional: list[Requirement]`, `stories: list[UserStory]`, `criteria: list[AcceptanceCriterion]`, `assumptions: list[str]`, `questions: list[ClarifyingQuestion]`
- `Endpoint`: `method`, `path`, `request_schema: dict | None`, `response_schema: dict | None`, `status_codes: list[int]`, `criteria_ids: list[str]`
- `ModuleSpec`: `name`, `files: list[str]`, `depends_on: list[str]`
- `ArchitectureSpec`: `stack: str`, `modules: list[ModuleSpec]`, `tables: list[Table]`, `endpoints: list[Endpoint]`, `file_layout: list[str]`, `security_notes: list[str]`
- `TaskProfile`: `task_type`, `complexity`, `route: Route`, `needs_requirements: bool`, `needs_architecture: bool`, `agents: list[AgentName]`, `parallel_groups: list[list[str]]`, `validation: list[ValidationLevel]`, `classified_by: Literal["rules", "llm"]`, `confidence: float`, `reasons: list[str]`

### `plan.py`

- `DevTask`: `id` (`T1`), `title`, `kind: Literal["backend", "frontend", "tests", "migration", "fix"]`, `files: list[str]`, `interfaces: list[str]`, `depends_on: list[str]`, `criteria_ids: list[str]`, `ticket_key: str | None`
- `ImplementationPlan`: `tasks: list[DevTask]`

### `code.py`

- `FileBlock`: `path` (relative, validated), `content`
- `EditBlock`: `path`, `search`, `replace`
- `CodeChange`: `files: list[FileBlock]`, `edits: list[EditBlock]`, `handoff_note: str` (at most about 100 tokens)

### `reports.py`

- `TestFailure`: `test_id`, `file: str | None`, `line: int | None`, `message`, `trace_tail` (last 30 lines at most), `fingerprint` (stable hash of test id + normalised message)
- `TestReport`: `passed: int`, `failed: int`, `errors: int`, `skipped: int`, `duration_s`, `failures: list[TestFailure]`, `level_reached: ValidationLevel`, `criteria_coverage: dict[str, Literal["pass", "fail", "untested"]]`, `isolation: Literal["docker", "subprocess"]`, `install_network: Literal["none", "proxy", "open"] | None = None` (added for M02: the network the dependency install step had; `None` when no install ran), `passed_ids: list[str] = []` (added for M03: ids of the passing test cases; empty when the runner did not report them)
- `ReviewIssue`: `severity: Literal["blocking", "major", "minor"]`, `category`, `file`, `line: int | None`, `message`, `source: Literal["static", "llm"]`
- `ReviewReport`: `issues: list[ReviewIssue]`

### `llm.py`

- `Message`: `role: Literal["system", "user", "assistant"]`, `content`
- `LLMRequest`: `agent: AgentName`, `messages: list[Message]`, `max_tokens: int`, `temperature: float = 0`, `model_tier: Literal["cheap", "strong"] = "cheap"`, `cache_policy: Literal["never", "deterministic"] = "deterministic"`, `prompt_version: str`, `run_id: str | None`, `ticket_key: str | None`
- `LLMResponse`: `content`, `input_tokens: int | None`, `output_tokens: int | None`, `total_tokens: int | None`, `token_source: TokenSource`, `model`, `latency_ms: int`, `finish_reason: str | None`, `provider_meta: dict`, `cached: bool = False`
- `UsageRecord`: `id`, `run_id: str | None`, `ticket_key: str | None`, `agent: AgentName`, `model`, `attempt: int`, `input_tokens: int | None`, `output_tokens: int | None`, `token_source`, `cost_usd: float | None`, `cost_source: CostSource`, `latency_ms`, `cache_hit: bool`, `status: Literal["ok", "error"]`, `error_type: str | None`, `created_at`

### `security.py`

- `SecretKind`: `api_key`, `private_key`, `jwt`, `bearer_token`, `connection_string`, `password`, `high_entropy`, `email`, `phone`, `custom`
- `SecretFinding`: `kind: SecretKind`, `location: str` (`request`, `file`, `database`, `prompt`), `path: str | None`, `line: int | None`, `fingerprint: str` (first 12 hex chars of SHA-256 of the value; the value itself is never stored), `placeholder: str` (`[REDACTED:api_key_1]`)
- `RedactionResult`: `text: str` (redacted), `findings: list[SecretFinding]`
- `RedactionSummary`: `counts: dict[str, int]` (per `SecretKind`), `findings: list[SecretFinding]`

Optional fields added to other schemas for this (defaults keep old data valid): `ProjectProfile.secret_findings: list[SecretFinding] = []`, `UsageRecord.redactions: int = 0`.

### `tickets.py`

- `TicketType`: `epic`, `story`, `design`, `task`, `bug`
- `TicketStatus`: `todo`, `in_progress`, `in_review`, `resolved`, `closed`
- `TicketMarker`: `blocked`, `escalated`, `parked`, `unsafe`, `unverified`
- `LedgerState` (task tickets only): `pending`, `ready`, `running`, `task_check`, `retry_queued`, `merge_queue`, `done`, `parked`
- `Ticket`: `key` (`LM-6`), `project_id`, `epic_key: str | None`, `type`, `title`, `description`, `status`, `ledger_state: LedgerState | None`, `priority: int`, `assignee: str` (agent name or `user`), `criteria_ids: list[str]`, `attempts: int`, `tokens_in: int`, `tokens_out: int`, `cost_usd: float | None`, `markers: list[TicketMarker]`, `created_at`, `updated_at`
- `TicketLink`: `from_key`, `to_key`, `kind: Literal["blocks", "caused_by", "relates"]`
- `Comment`: `id`, `ticket_key`, `author`, `body`, `created_at`
- `TicketEvent`: `id: int` (monotonic), `project_id`, `ticket_key: str | None`, `kind` (for example `created`, `status_changed`, `ledger_changed`, `comment`, `usage`, `alert`), `data: dict`, `actor`, `created_at`

### `alerts.py`

- `AlertKind`: `provider_failure` (4), `high_impact_ambiguity` (7), `low_pass_rate` (10)
- `Alert`: `id`, `run_id`, `ticket_key: str | None`, `kind`, `severity`, `question`, `evidence: str`, `options: list[str]`, `default_option: str`, `deadline: datetime`, `status: Literal["open", "answered", "defaulted"]`, `answer: str | None`

### `runs.py`

- `RunStatus`: `queued`, `running`, `waiting_human`, `done`, `partial`, `failed`
- `Run`: `id`, `project_id`, `epic_key`, `strategy`, `preset`, `status`, `stop_reason: str | None`, `started_at`, `finished_at: datetime | None`
- `JobKind`: `onboard`, `run_epic`, `resume` (answer to an alert or a retry after alert 4), `preview`, `cleanup`. Added for M06 (backward-compatible): `push_branch` (payload `{run_id, open_pr}`) and `write_back` (payload `{run_id, confirm: true}`), enqueued by the delivery page's opt-in actions and executed by M07.
- `Job`: `id`, `kind`, `payload: dict`, `status: Literal["queued", "running", "done", "failed"]`, `attempts`, `locked_by: str | None`, `created_at`, `updated_at`
- `DeliveryLabel`: `needs_review`, `unsafe`, `partial`, `unverified`
- `Delivery`: `run_id`, `preview_url: str | None`, `zip_path: str | None`, `report_path`, `pass_rate: float | None`, `labels: list[DeliveryLabel]`, `branch: str | None`, `pr_url: str | None`

## Interfaces (`factory/core/interfaces.py`, `typing.Protocol`)

```python
class LLMGateway(Protocol):
    async def call(self, request: LLMRequest) -> LLMResponse: ...
    # raises BudgetExceeded, ProviderFatal, ParseError never (parsing is the caller's job)

class SandboxClient(Protocol):
    def run_checks(self, workspace: Path, profile: ProjectProfile,
                   levels: list[ValidationLevel], test_ids: list[str] | None = None) -> TestReport: ...
    def start_preview(self, workspace: Path, profile: ProjectProfile, run_id: str) -> PreviewHandle: ...
    def stop_preview(self, preview_id: str) -> None: ...
    def run_smoke(self, handle: PreviewHandle, endpoints: list[Endpoint]) -> TestReport: ...

class Agent(Protocol[I, O]):
    name: AgentName
    async def run(self, data: I, ctx: AgentContext) -> O: ...

class TicketWriter(Protocol):   # implemented by M05's ticket service
    def create(self, ticket: Ticket) -> Ticket: ...
    def move(self, key: str, to: TicketStatus, reason: str, actor: str = "orchestrator") -> None: ...
    def set_ledger(self, key: str, state: LedgerState) -> None: ...
    def comment(self, key: str, author: str, body: str) -> None: ...
    def link(self, link: TicketLink) -> None: ...
    def mark(self, key: str, marker: TicketMarker, on: bool = True) -> None: ...
```

- `PreviewHandle`: `id`, `url`, `container_id: str | None`, `expires_at`
- `AgentContext`: `gateway: LLMGateway`, `run_id`, `ticket_key: str | None`, `policy: Policy`, `profile: ProjectProfile | None`

## Errors (`factory/core/errors.py`)

`FactoryError` (base) → `ConfigError`, `ContractError`, `PathViolation`, `BudgetExceeded`, `ProviderError` → (`ProviderRetryable` → `RateLimited`, `ProviderTimeout`), `ProviderFatal`; `ParseError`; `SandboxError` → `SandboxViolation`, `SandboxUnavailable`.

## Storage (`factory/storage/`)

- SQLite file at `FACTORY_DATA_DIR/factory.db`, WAL mode, foreign keys on. Web app and worker share it.
- Numbered SQL migrations in `factory/storage/migrations/`, applied at start-up; a `schema_version` table.
- Tables: `projects`, `project_profiles`, `runs`, `jobs`, `tickets`, `ticket_links`, `comments`, `ticket_events`, `alerts`, `usage_records`, `llm_cache`, `deliveries`, `previews`. Lists and dicts are stored as JSON text.
- Repositories: one class per aggregate (`ProjectRepo`, `TicketRepo`, `RunRepo`, `JobQueue`, `EventLog`, `AlertRepo`, `UsageRepo`, `CacheRepo`, `DeliveryRepo`) returning schema models, never raw rows.
- `TicketRepo.next_key(project_id)` allocates keys atomically (`LM-1`, `LM-2`, ...).
- `JobQueue.claim(worker_id)` atomically moves the oldest queued job to running; a running job whose lock is older than the stall timeout can be reclaimed.
- `EventLog.append(...)` is called inside the same transaction as every ticket write; `EventLog.since(project_id, after_id)` serves SSE and polling.

## Safety

- `factory/core/paths.py`: `safe_join(root, relative)` rejects absolute paths, `..`, drive letters and symlinks that leave the root (`PathViolation`). `is_allowed_source(path)` checks `FACTORY_ALLOWED_ROOTS`.
- `factory/core/redaction.py`: the single sensitive-data guard, deterministic (regex and entropy, no LLM). Used by the logging filter, the LLM gateway (M01), onboarding (M03), the request form (M06) and the report (M07).
  - `scan(text, location, path=None) -> list[SecretFinding]` and `redact(text, location, path=None, mapping=None) -> RedactionResult`.
  - Built-in patterns: provider keys (`sk-`, `sk-ant-`, `ghp_`, `github_pat_`, `AKIA`, `AIza`, `xox[abp]-`), PEM private key blocks, JWTs, `Bearer` / `Authorization` values, URLs with `user:password@`, assignments to names containing `password`, `passwd`, `secret`, `token`, `api_key`, `apikey`, `access_key` with a literal value of at least `min_secret_len`, and high-entropy literals (Shannon entropy over `entropy_threshold`) in such assignments. Emails and phone numbers only when `redaction.pii` is on. Plus `extra_patterns`, minus `allow_patterns`.
  - Values of the factory's own secret settings (`LLM_API_KEY`, `GITHUB_TOKEN`, and so on) are always redacted wherever they appear.
  - Not flagged: references such as `os.environ["X"]`, `process.env.X`, `${X}`, `<placeholder>`, `changeme`, `xxx`, empty strings.
  - `mapping` (a dict kept per run) makes placeholders stable: the same value always gets the same placeholder within a run, so code context stays consistent across calls. The mapping holds fingerprints to placeholders only, never values.
  - Raw secret values never leave the function: not in findings, events, logs, exceptions or the database.
- `factory/core/logging.py`: a filter that runs `redact` on every log record, so the same patterns apply to logs.

## Acceptance criteria

- **AC-M00-01** `pip install -e ".[dev]"` and `pytest` succeed on a clean checkout (Python 3.11+).
- **AC-M00-02** Every schema above exists with the exact field names; round-trip JSON serialisation works for each.
- **AC-M00-03** The policy loads from `config/policy.yaml`; an invalid edit keeps the last valid policy and logs an error; a valid edit is picked up without restart.
- **AC-M00-04** Settings read from environment and `.env`; `LLM_API_KEY` never appears in `repr`, logs or exceptions.
- **AC-M00-05** `safe_join` rejects `../x`, absolute paths and paths outside the root on Windows and POSIX.
- **AC-M00-06** Migrations create all tables on an empty database and are idempotent.
- **AC-M00-07** Ticket keys are unique and sequential per project under concurrent allocation (two threads).
- **AC-M00-08** `JobQueue.claim` never hands the same job to two workers; stale locks are reclaimable.
- **AC-M00-09** Every ticket write appends exactly one event in the same transaction; `EventLog.since` returns events in order.
- **AC-M00-10** Unknown cost is stored and returned as `None`, never `0`.
- **AC-M00-12** `redact` finds every sample in `fixtures/redaction/secrets/` (one per `SecretKind`) and replaces it with a placeholder; the raw value appears nowhere in the result, the findings or their JSON. The clean samples in `fixtures/redaction/clean/` (environment-variable references, placeholders, ordinary code) produce no findings.
- **AC-M00-13** With a shared `mapping`, the same secret gets the same placeholder across two calls, and two different secrets get different placeholders.
- **AC-M00-11** `scripts/seed_demo.py` creates one project, one epic, and at least 8 tickets across all five statuses, with links, comments, usage records and one open alert.
