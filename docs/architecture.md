# Architecture summary

This is the in-repo summary of the agreed design. The full illustrated design document is "AI Software Factory: Workflow and Design" (claude.ai artifact `https://claude.ai/artifact/7G6qX9uto3sKufDmEJ5bvH`). If the two disagree, this file and the module specifications win.

## Goals, in priority order

1. Lowest API cost and token use
2. Shortest end-to-end time
3. Correct, tested software (never traded away for tokens)
4. Few calls and retries, reproducible runs

## Locked decisions

| # | Decision |
|---|---|
| 1 | New projects use a fixed template: FastAPI + SQLite + pytest, Swagger at `/docs`, plus one plain HTML+JS page for new apps. |
| 2 | Existing projects stay in their own language. Language profiles: Python, Node/JavaScript/TypeScript, Java, C#. Unknown language: analysis-only mode. |
| 3 | Sandbox: Docker primary (no network, resource limits); subprocess fallback with a visible "reduced isolation" warning. |
| 4 | Projects come from a GitHub repository (clone), a local folder (copy) or a new template. The original is never modified unless write-back or branch push is explicitly used. |
| 5 | Missing requirements: assume and record. A pause happens only for alert 7. |
| 6 | No LangChain. LangGraph plus our own httpx-based provider adapter configured by YAML. |
| 7 | Web app: FastAPI + Jinja + HTMX, Jira-style board per project. Server-sent events with polling fallback; drag and drop to reorder priority. |
| 8 | Fully automated. Humans are alerted only for alerts 4, 7 and 10. |
| 9 | Automatic local previews of generated apps (localhost only, TTL). Never production deployment. |
| 10 | Every demo extra sits behind a feature flag; the core flow works with all flags off. |
| 11 | Auth behind `AUTH_MODE` (`none` for the demo). Login with Coditas and Sunset UI are blocked until their docs can be read. |
| 12 | Sensitive-data guard, always on: one deterministic redactor (`factory/core/redaction.py`) used at the request form (inline warning), onboarding (repo scan), the LLM gateway (final checkpoint: nothing unredacted reaches the provider), logs and delivery (report section, outgoing diff check). Repository and user content is wrapped as data in prompts against prompt injection. Values are never stored; only kind, location and fingerprint. |

## Workflow: seven automatic stages

1. **Create epic.** The user submits a request with a source (GitHub URL, local folder, new project). The only required human step.
2. **Onboard project.** Copy into `workspaces/`, detect language, index code, analyse database schema (never rows), run baseline tests. No LLM. Cached by commit or fingerprint.
3. **Classify and specify.** Rules choose task type, complexity and route; an LLM only if rules are unsure. Feature: one combined analyst+architect call. New app: analyst then architect. Bug fix: no spec.
4. **Plan tickets.** Task tickets with "blocks" links. Deterministic split; LLM only for complex dependency graphs.
5. **Parallel build.** Ready tasks claimed into free slots (max 3). Developer writes code as file blocks; QA writes tests from the criteria at the same time.
6. **Verify and merge.** Per-task checks in the sandbox (cheapest first), then a merge queue integrates tasks one at a time with full tests; bisect finds the breaking task. Fix loop: max 2 retries with only the failing context; then park.
7. **Preview and deliver.** Build image, start on localhost, health check, contract smoke tests over HTTP, report.

## Agents

| Agent | Runs when | Output | LLM use |
|---|---|---|---|
| Task Classifier | Every request | `TaskProfile` | Rules first; one cheap call if unsure |
| Business Analyst | Feature, new app | `RequirementsSpec` | One call (combined with Architect for features) |
| Solution Architect | New app, complex feature | `ArchitectureSpec` | One call |
| Task Planner | All but one-file fixes | `ImplementationPlan` | Deterministic; LLM only if complex |
| Developer | Each task and fix | File blocks or edit blocks + handoff note | One call per task or fix |
| QA Engineer | Parallel with Developer | Criteria tests; contract tests generated without LLM; parsed `TestReport` | One call for criteria tests |
| Code Reviewer | After tests pass | `ReviewReport` | Static checks; LLM only if complex and budget left |

Agents never call each other and never write tickets. The orchestrator routes; the ticket service writes.

## Tickets and board

- Types: Epic (user), Story (Analyst), Design (Architect), Task (Planner), Bug (QA or Reviewer).
- Columns: To do, In progress, In review, Resolved, Closed. Markers: Blocked, Escalated.
- Moves: To do (creator) → In progress (orchestrator claims) → In review (output validated) → Resolved (tests pass) → Closed (delivered). No agent resolves its own ticket.
- Task lifecycle inside the ledger: Pending → Ready → Running → Task check → Merge queue → Done; failures → Retry queued (max 2) → Running; merge failure → bisect → reopen the breaking task; exhausted → Parked.

## Human alerts

| Alert | Trigger | Safe default |
|---|---|---|
| 4 Provider failure | Auth failure, quota exhausted, persistent outage | Checkpoint and wait; resume when back |
| 7 High-impact ambiguity | Contradictions; personal data, payments or access decisions | Most restrictive option, recorded as an assumption |
| 10 Low pass rate | Acceptance-criteria pass rate below threshold (default 80%) at delivery | Deliver labelled "needs review" |

Everything else is handled by agents: security findings (delivered marked unsafe), sandbox violations (kill, quarantine, regenerate once), budget limits (partial delivery), no-progress fixes (park), regressions (discard change), out-of-scope requests (reject), ordinary failures (retry, fix loop).

## Patterns adopted

From Gastown: durable work items, per-task workspaces, merge queue with bisect, handoff notes, escalation severity, concurrency cap. From Symphony: workflow policy file with hot reload, single state owner with claims, two kinds of retry, stall timeouts, visible human-handoff state, JSON status API. Not adopted: LLM coordinators or patrol agents, large agent fleets, agents writing to trackers.

## Runtime

One `docker compose up`: web app, worker (SQLite job table), sandbox broker (only Docker user), reaper; one volume for SQLite and workspaces. Sandbox containers: no network (except the registry-only dependency install step), CPU/memory/process limits, read-only root, non-root, capabilities dropped, timeout, labelled for cleanup. Concurrency: 1–2 epics, 3 tasks per epic, 3 sandboxes, 3 previews.

## Cost controls

Rule-based routing, combined spec call for features, deterministic QA/review/tickets, compact spec summaries and handoff notes instead of full files, edit blocks for fixes, cache for deterministic calls, budgets (tokens, cost, time, calls, retries) checked before every call, model tier routing, record and replay for tests.

## Competition-day configuration

`.env`: `LLM_API_KEY` (and optional `GITHUB_TOKEN`). `config/providers/competition.yaml`: base URL, auth header, request template, response field paths, error map, capabilities, timeouts, rate limits. `config/models.yaml`: model names, prices if published, context windows, tiers. Run `scripts/probe_provider.py` first. No code changes expected.
