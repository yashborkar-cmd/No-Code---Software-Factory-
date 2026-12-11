# M07 Delivery and integrations: specification

## Purpose

Package the result of a run: report, downloadable project, preview link, and the optional outward actions (GitHub branch and pull request, write-back to the local folder, notifications). Every outward action is explicit, opt-in and reversible.

## Scope

`factory/delivery/`: delivery builder, report generator, zip, preview hand-off, GitHub branch push and PR, local write-back, notifier (Slack and email webhooks).

## Delivery builder

`build_delivery(run_id, state, deps) -> Delivery`:

1. Compute the criteria pass rate from the final `TestReport.criteria_coverage` (passed / total criteria; `None` if there are no criteria).
2. Labels: `partial` (stop reason set), `unsafe` (unresolved blocking security issue), `unverified` (no tests run), `needs_review` (pass rate below threshold, set by M05 alert 10).
3. If the route produced runnable code and the mode is not `analysis_only`: start the preview through `SandboxClient.start_preview` and run `run_smoke`; failures are recorded in the report, not raised.
4. Write the report and zip; store the `Delivery` row.
5. If `features.github_pr` and the project source is GitHub and the run's policy option `auto_pr` is true: push a branch and open a PR (below). Otherwise the delivery page offers it as a button.

## Report (`report.py`)

`data/deliveries/<run_id>/report.md` and `report.html` (same content):

- Summary: request, route, status, labels, pass rate, preview URL and expiry.
- Criteria-to-test table: criterion, tests, result.
- Assumptions (from the analyst and alert-7 defaults).
- Architecture summary (modules, endpoints, tables) when produced.
- Changed files with line counts; parked tasks and why.
- Metrics: calls, tokens with source, cost or unknown, time, retries, cache hits, agents run and skipped.
- Sensitive data: counts per kind masked before reaching the model (from `redaction` events), split into "in your request" and "in the repository". Secrets already in the repository are listed by file and line with a recommendation to move them to environment variables. Never the values.
- For new apps: README with setup and run instructions, API docs link (`/docs`), deployment files (Dockerfile, compose file, sample CI workflow) generated from templates.

## Zip (`package.py`)

`data/deliveries/<run_id>/project.zip`: the final `main/` workspace without dependency folders, caches or secrets; includes the report.

Outgoing secret check: before the zip is written, a branch is pushed or files are written back, the factory's own diff (changed and added lines only) is scanned with `redaction.scan`. A secret introduced by the factory blocks the push and write-back and adds the `unsafe` label; the zip is still built, with that value replaced by its placeholder. Secrets that were already in the repository are reported, not changed.

## GitHub branch and pull request (`github.py`, flag `github_pr`)

- Branch `factory/<epic-key-lowercase>` created from the cloned commit; commit the run's changes with message `<epic key>: <epic title>`; push with `GITHUB_TOKEN` (header-based auth, never in the URL).
- Open a PR via the GitHub REST API: title from the epic, body = report summary + criteria table + labels. Draft PR when any label is present.
- Never push to the default branch, never force-push, never merge, never delete branches. If the branch exists, add a numeric suffix.
- Store `branch` and `pr_url` on the `Delivery`.

## Local write-back (`writeback.py`, flag `local_writeback`)

Only on an explicit user action from the delivery page with a confirmation:

- Source must be `local` and still pass `is_allowed_source`.
- If the folder is a git repository: create a new branch there (`factory/<epic-key>`) and commit; never touch the current branch's working tree if it has uncommitted changes (refuse with a reason).
- Otherwise: copy a backup of every file about to change to `<folder>/.factory-backup/<run_id>/`, then write the changed files. Deleted files are moved to the backup, not removed.
- Records what was written in the run's events.

## Notifier (`notify.py`, flag `notifications`)

- Sends alert messages (kind, question, default, deadline, link) and delivery summaries.
- Slack: incoming webhook `SLACK_WEBHOOK_URL` (JSON `text` + blocks). Email: SMTP settings `ALERT_EMAIL_*`.
- Failures to notify are logged and never break the run. No message contains code, secrets or row data.

## Acceptance criteria

- **AC-M07-01** A finished mock run produces report.md, report.html and project.zip; the zip has no `.env`, `node_modules`, `.venv` or cache folders.
- **AC-M07-02** Pass rate and labels are computed correctly for full, partial, unsafe and unverified fixtures.
- **AC-M07-03** Preview failure is recorded in the report and does not fail the delivery.
- **AC-M07-04** (flag) Against a local bare repository and a mocked GitHub API: the branch is pushed with the expected name, the PR request has the right title, body and draft state, and the default branch is untouched; the token never appears in logs.
- **AC-M07-05** (flag) Write-back to a git folder creates a branch and commits; with uncommitted changes it refuses; to a plain folder it creates backups first.
- **AC-M07-06** (flag) Slack and email notifications are sent with the expected payloads (mocked transport); a transport error is logged and ignored.
- **AC-M07-08** The report shows the sensitive-data counts and repository findings without any value; a fixture diff that adds a hard-coded key blocks the branch push and write-back, sets `unsafe`, and the zip contains the placeholder instead of the key.
- **AC-M07-07** New-app deliveries include README, Dockerfile, compose file and a sample CI workflow.
