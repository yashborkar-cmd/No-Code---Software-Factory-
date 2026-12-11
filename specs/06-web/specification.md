# M06 Web app and board: specification

## Purpose

The only user interface: create projects and epics, watch the Jira-style board live, answer rare alerts, see deliveries and metrics. It reads from the database and enqueues jobs; it never runs agents or the sandbox.

## Scope

`factory/web/`: FastAPI app, Jinja templates and macros, HTMX interactions, server-sent events, drag and drop, JSON status API, auth hook. Works against seeded data (`scripts/seed_demo.py`) before the real flow exists.

## Pages

| Path | Page | Contents and actions |
|---|---|---|
| `/` | Projects home | Projects with source, language, mode, last run status, total tokens; "Add project" form (GitHub URL + branch, local path, or new project; name; key) → enqueues `onboard` job |
| `/projects/{id}` | Project board | Columns To do, In progress, In review, Resolved, Closed; cards with key, type badge, title, assignee (agent or user), tokens, attempts, markers (blocked, escalated, parked, unsafe, unverified); epic header with progress bar and run status; "Needs you" lane when alerts are open; onboarding progress while it runs; "Create epic" button |
| `/projects/{id}/epics/new` | Create epic | Request text, budget preset (Lean, Balanced, Thorough), strategy (default parallel), optional branch name → creates epic ticket + run + `run_epic` job, redirects to the board |
| `/tickets/{key}` | Ticket detail | Description, acceptance criteria, ledger state, handoff notes, comments, failures, links, history (events), usage rows |
| `/alerts/{id}` | Alert | Question, evidence, options, default, countdown; answer form |
| `/runs/{id}/delivery` | Delivery page | Labels (needs review, unsafe, partial, unverified), preview link and expiry, criteria-to-test table, assumptions, changed files (diff view), downloads (zip, report), branch and PR links, actions: push branch / open PR (when enabled), write back to local folder (when enabled, with confirmation) |
| `/metrics` and `/runs/{id}/metrics` | Metrics | Calls, tokens in/out with source badges (provider, estimated), cost or "unknown", average latency, retries, cache hits and misses, agents run and skipped, per-agent and per-ticket tables, run duration, test pass rate |
| `/compare` | Strategy comparison (flag `strategy_comparison`) | Side-by-side results of sequential, adaptive and parallel runs of the same benchmark tasks from `data/benchmarks/*.json` (written by M08): calls, tokens, cost or unknown, time, pass rate; measured and estimated values never mixed |

All numbers that are estimates carry an "estimated" badge; unknown cost shows "unknown", never 0. A run in subprocess isolation shows a "reduced isolation" badge.

## Sensitive-data warning

- The Create epic form, the alert answer box and the API equivalents check free text with `factory.core.redaction.scan` (`POST /scan`, HTMX on input with a 500 ms debounce, and again on submit). The check runs on the server, so the rule set is the same as everywhere else.
- If anything is found, an inline warning (not an alert; it does not count toward alerts 4, 7 and 10) lists the kinds found, for example "Looks like a database password and an API key. They will be replaced with placeholders before anything is stored or sent to the model." Two buttons: **Edit request** and **Continue with masking**.
- Only the redacted text is stored (epic description, alert answer) and sent on. The raw text is never written to the database, the event log or the logs. The API behaves the same way and returns the findings in its response.
- The board header and the run page show a "N secrets masked" badge from the `redaction` events, with counts per kind on hover. Values are never shown.

## Live updates

- With `features.sse` on: `GET /projects/{id}/events` streams new `TicketEvent`s from the event log (`EventLog.since`), with `Last-Event-ID` resume. HTMX `sse` extension swaps the affected card or column.
- With it off (or if the stream drops): HTMX polling every 2 s of `GET /projects/{id}/board?after=<event_id>` returning only changed cards.

## Drag and drop (flag `drag_drop`)

SortableJS within the To do column only, to reorder priority (`POST /tickets/{key}/priority`). Cards cannot be dragged between columns: status is owned by the orchestrator. The new priority affects which ready task is claimed next.

## JSON API (`/api/v1`)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/state` | Running runs, open alerts, queue length, sandbox and preview counts |
| GET | `/api/v1/projects/{id}` | Project, profile summary, tickets |
| GET | `/api/v1/runs/{id}` | Run, budget snapshot, totals, delivery |
| POST | `/api/v1/projects` | Same as the Add project form |
| POST | `/api/v1/projects/{id}/epics` | Same as Create epic |
| POST | `/api/v1/alerts/{id}/answer` | Answer an alert (enqueues resume) |
| POST | `/api/v1/runs/{id}/resume` | Retry a run paused by alert 4 |
| POST | `/api/v1/scan` | Check free text for sensitive data; returns findings (kinds and placeholders only) |

## Auth

`AUTH_MODE=none`: no login. A dependency `current_user()` returns a fixed demo user. `AUTH_MODE=potato` is a placeholder raising a clear error until the Login with Coditas docs are available. All routes use the dependency, so adding real auth touches one file.

## UI components

Jinja macros in `templates/components/`: `card`, `badge`, `column`, `metric_tile`, `table`, `alert_card`, `progress`. Plain CSS with variables (light and dark). No frontend build. HTMX and SortableJS from pinned CDN versions with a local fallback copy in `static/vendor/`. Sunset UI can replace the macros later.

## Acceptance criteria

- **AC-M06-01** All pages render with seeded data; no page errors (test client crawl).
- **AC-M06-02** Add project and Create epic enqueue the right jobs and create the right rows; invalid input shows inline errors.
- **AC-M06-03** Local paths outside allowed roots are rejected in the form.
- **AC-M06-04** A ticket event appended to the log appears on an open board within 2 s via SSE, and via polling with SSE off.
- **AC-M06-05** Dragging in To do updates priority; cross-column moves are impossible.
- **AC-M06-06** Answering an alert enqueues a resume and the alert leaves the Needs you lane.
- **AC-M06-07** Estimated tokens and unknown cost are labelled correctly on metrics pages (no "$0").
- **AC-M06-08** The comparison page renders three strategies from a sample results file and refuses to mix estimated with measured figures.
- **AC-M06-09** The JSON API returns valid schema-shaped data for each endpoint.
- **AC-M06-11** Typing a fake API key and a connection string with a password into Create epic shows the warning with both kinds; after "Continue with masking", the stored epic description, the event log and the logs contain placeholders and never the raw values; the board shows the "secrets masked" badge.
- **AC-M06-10** Pages are usable at 1280 px and 390 px widths (no horizontal scroll on the board; columns stack on narrow screens).
