# M05 Orchestration: specification

## Purpose

Run an epic end to end with LangGraph: route by task type, run agents, manage the task ledger and workspaces, verify, merge, fix, raise alerts, stop safely on budget, and hand off to delivery. Own the ticket service (the only writer of tickets) and the worker process.

## Scope

`factory/orchestration/`: state, graph, nodes, routing, ticket service, ledger, workspace manager, merge queue (with bisect), fix loop, alerts, strategies, worker.

## Worker (`worker.py`)

`python -m factory.orchestration.worker`: loop claiming jobs from `JobQueue` (M00); `onboard` → M03 `onboard()`, `run_epic` → `run_epic(run_id)`, `resume` → resume the run's LangGraph thread with the alert answer (or a plain retry after alert 4), `preview` and `cleanup` → M02/M07. Up to `concurrency.max_epics` epics at once (asyncio tasks). Graceful shutdown; on restart, `running` runs resume from their LangGraph checkpoint.

## State (`state.py`)

`FactoryState` (TypedDict) holds ids and small values; large artifacts live in the workspace or database.

| Field | Type | Reducer |
|---|---|---|
| `run_id`, `project_id`, `epic_key`, `request`, `strategy`, `preset` | str | replace |
| `profile_ref` | fingerprint | replace |
| `task_profile` | `TaskProfile` | replace |
| `requirements`, `architecture` | models or `None` | replace |
| `plan` | `ImplementationPlan` | replace |
| `task_results` | dict task_id → result summary | merge dicts |
| `handoff_notes` | dict task_id → str | merge dicts |
| `test_report`, `review` | latest models | replace |
| `alerts` | list of alert ids | append |
| `errors` | list[str] | append |
| `skipped_agents` | list[AgentName] | append (dedupe) |
| `stop_reason` | str or `None` | replace |
| `budget` | snapshot dict | replace |

## Graph (`graph.py`)

Nodes and edges:

```
intake → onboard_check → classify ─┬─ bug_fix ──→ locate_context ──┐
                                   ├─ feature ──→ spec_combined ────┤
                                   ├─ new_app ──→ analyst → architect┤
                                   └─ analysis_only → plan_only → deliver
            (questions with impact=high & blocking → alert_7 gate, then continue)
plan → dispatch (Send per ready task + one QA criteria-test task) → task_worker* → collect
collect → [more ready tasks?] → dispatch | merge_queue
merge_queue → integration_check ─ pass → review → [blocking issues?] → fix | preview → deliver
                                 └ fail → bisect (flag) or last-merged task → fix
fix → task_worker (retry) ; exhausted → park
deliver → END
```

- Every node checks `stop_reason`; any node may set it (budget, fatal provider error) and route to `deliver` for a partial result.
- `Send` fan-out with at most `concurrency.max_tasks_per_epic` tasks in flight; `collect` waits for the batch.
- Checkpointer: LangGraph SQLite checkpointer at `data/checkpoints.db`, thread id = run id.

## Strategies (`strategies.py`)

The same graph, configured by `Strategy`:

- `sequential` (baseline): every agent runs (no skipping by route), tasks one at a time, cache off, no combined spec call.
- `adaptive`: route-based skipping, combined spec, cache on, tasks one at a time.
- `parallel`: adaptive plus the `Send` fan-out.

Used by M08's comparison runner; the normal default is `parallel`.

## Ticket service (`tickets.py`, implements `TicketWriter`)

- The only code that writes tickets. Templates (no LLM) turn agent outputs into tickets: stories from `UserStory`, design tickets from `ArchitectureSpec` sections, task tickets from `DevTask`, bugs from `BugDraft`, comments from handoff notes and failure summaries.
- Allowed status transitions (others raise `ContractError`):

| From | To | When |
|---|---|---|
| todo | in_progress | orchestrator claims the task |
| in_progress | in_review | agent output parsed and written to the task workspace |
| in_review | resolved | task checks and its merge pass |
| in_review | in_progress | checks fail and a retry starts |
| resolved | closed | delivery completes |
| any open | todo | bisect reopens it |

- Story tickets resolve when all their criteria tests pass after the final merge; design tickets resolve when the review passes; the epic closes at delivery.
- Every write emits an event (M00 event log).

## Ledger and workspaces (`ledger.py`, `workspaces.py`)

- Ledger state per task ticket (`LedgerState`), persisted on the ticket. Claim = atomic update `ready → running` so no task runs twice.
- Run workspace: copy of `base/` at `runs/<run_id>/main/`. Task workspace: copy of `main/` at the task's start at `runs/<run_id>/tasks/<task_id>/`. The developer's `CodeChange` applies only inside the task workspace (`safe_join`).
- Each task records its diff against the `main/` snapshot it started from (file-level patch set).

## Task worker (subgraph `task_worker`)

1. Claim (ledger `running`, ticket `in_progress`).
2. Developer call → apply `CodeChange` (rejected edits → one targeted retry inside the developer).
3. Static safety scan (M02) on changed files; blocking issue → fix attempt.
4. `run_checks(levels=[compile, import, lint, contract])` limited to the task's tests where possible (ledger `task_check`, ticket `in_review`).
5. Pass → ledger `merge_queue`; fail → fix loop.

## Merge queue (`merge_queue.py`)

- Tasks enter in dependency order. Each merge applies the task's patch set onto `main/`, then runs full checks (all levels, all tests, baseline tests).
- Conflict (patch does not apply): the task is reopened with the current `main/` content as context (counts as a retry).
- Failure after merging task X:
  - `features.bisect` off: blame X.
  - on, with several tasks merged since the last green state: revert to the last green snapshot and re-apply tasks one at a time (binary split when more than 2) to find the first failing one; blame it; keep the others merged.
- Regression: any baseline test that passed before and fails now blames the last merged task; if the fix loop cannot restore it, that task's patch is discarded and its ticket parked with marker `parked`.
- Green state snapshots are kept (`runs/<run_id>/snapshots/<n>/`, hardlinks or copies) for bisect and rollback.

## Fix loop (`fix_loop.py`)

- Input to the developer: the failing tests' ids, messages and trace tails, located snippets for the failing frames, the related criteria, a summary of the previous attempt. Nothing else.
- Max `retries.fix_loop_max` per task (from the preset). Each failure's fingerprint is compared with the previous attempt's: identical fingerprints → stop early (no progress) → park.
- Parked task: ticket marker `parked`, dependent tasks become `parked` too (blocked marker), independent tasks continue.

## Alerts (`alerts.py`)

| Alert | Raised when | Scope paused | Default on deadline |
|---|---|---|---|
| 4 provider failure | `ProviderFatal` from the gateway | whole run (no LLM possible) | stay paused at the checkpoint; the run resumes when an operator retries or the provider check passes again; delivery of a partial result after `alerts.deadline_s.provider_failure` |
| 7 high-impact ambiguity | analyst question with `blocking=true` and `impact=high` | stories touching that question | apply `default_answer` (most restrictive), record as assumption |
| 10 low pass rate | at delivery, criteria pass rate < `alerts.pass_rate_threshold` | none | deliver labelled `needs_review` (notification only) |

- One alert per root cause (dedupe by kind + fingerprint). Alert creation writes an `Alert`, marks affected tickets `escalated`, emits an event, and calls the notifier (M07) when `features.notifications` is on.
- Waiting uses LangGraph `interrupt` for alert 7 and 4; the answer (from the web app) resumes the thread with `Command(resume=answer)`. A deadline sweeper in the worker applies defaults.

## Agent-owned failure handling (no alert)

| Event | Action |
|---|---|
| `BudgetExceeded` | `stop_reason = budget:<kind>`; finish in-flight sandbox runs; deliver partial with label `partial` |
| `SandboxViolation` | quarantine the task workspace, regenerate the task once with a stricter note, then park |
| Unfixable blocking security issue | deliver with label `unsafe`; ticket marker `unsafe` |
| Regression not fixable | discard the task's patch, park it |
| No test command (`mode == unverified`) | skip test levels, label `unverified` |
| Out of scope (`analysis_only`) | plan only; deliver spec and tickets, no code |

## Delivery hand-off

`deliver` node calls M07 `build_delivery(run_id, state) -> Delivery` (report, zip, preview, optional branch/PR, optional write-back), computes the criteria pass rate, raises alert 10 if needed, closes tickets, sets the run status (`done`, `partial` or `failed`).

## Acceptance criteria

- **AC-M05-01** On the mock provider, the new-app route runs end to end and delivers a passing template-based app; ticket statuses end in `closed`.
- **AC-M05-02** The bug-fix route makes at most 2 LLM calls on the fixture bug and skips analyst, architect and planner LLM calls (recorded in `skipped_agents`).
- **AC-M05-03** The feature route uses exactly one spec call.
- **AC-M05-04** Parallel strategy runs independent tasks concurrently (overlapping timestamps) and never more than the cap.
- **AC-M05-05** Illegal ticket transitions raise; every transition emits one event; no agent code path writes tickets.
- **AC-M05-06** A failing task check triggers the fix loop with only failure context; identical fingerprints stop it early; exhaustion parks the task and its dependents while others finish.
- **AC-M05-07** (flag) Bisect finds the breaking task among 3 merged tasks and reopens only it.
- **AC-M05-08** A regression against the baseline discards the offending patch when unfixable.
- **AC-M05-09** Budget exhaustion mid-run yields a `partial` delivery and run status `partial`.
- **AC-M05-10** Alert 7 pauses only affected stories, resumes on an answer, and applies the default after the deadline.
- **AC-M05-11** Alert 4 pauses the run; after the provider recovers, the run resumes from the checkpoint without repeating finished nodes.
- **AC-M05-12** Alert 10 is raised below the threshold and the delivery is labelled `needs_review`.
- **AC-M05-13** Killing the worker mid-run and restarting resumes the run.
- **AC-M05-14** The three strategies run the same benchmark task with the same validation.
