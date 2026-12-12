# M07 Delivery and integrations: tasks

## Core

- [x] T07-01 Report generator (markdown and HTML) with criteria table and metrics. Proved by `tests/unit/m07/test_report.py`
- [x] T07-02 Zip packaging with exclusions (AC-M07-01). Proved by `tests/unit/m07/test_package.py::test_ac_m07_01_zip_has_no_env_dependencies_or_caches`
- [x] T07-03 Deployment files for new apps (AC-M07-07). Proved by `tests/unit/m07/test_deploy_files.py::test_ac_m07_07_new_app_gets_all_deployment_files`
- [x] T07-04 `build_delivery`: pass rate, labels, preview + smoke, idempotent (AC-M07-02, AC-M07-03). Proved by `tests/unit/m07/test_build.py::test_ac_m07_02_labels_for_full_partial_unsafe_and_unverified`, `::test_ac_m07_03_preview_failure_is_in_the_report_not_raised`, `::test_rebuilding_overwrites_files_and_row_and_replaces_the_preview`; M05 `tests/workflow` also run through it

- [x] T07-04a Sensitive-data report section and outgoing secret check before zip, push and write-back (AC-M07-08). Proved by `tests/unit/m07/test_build.py::test_ac_m07_08_report_shows_sensitive_counts_and_findings_without_values`, `::test_ac_m07_08_introduced_key_sets_unsafe_and_zip_has_the_placeholder`, `test_github.py::test_ac_m07_08_introduced_secret_blocks_the_push`, `test_writeback.py::test_ac_m07_08_introduced_secret_blocks_write_back`

## Flagged extras

- [x] T07-05 GitHub branch push and PR (`features.github_pr`) (AC-M07-04). Proved by `tests/unit/m07/test_github.py::test_ac_m07_04_branch_pushed_and_pr_opened_with_the_expected_request`, `::test_ac_m07_04_pr_is_a_draft_when_the_delivery_has_a_label`, `::test_ac_m07_04_token_never_appears_in_logs_events_or_files` (local bare repository, mocked API)
- [x] T07-06 Local write-back with git branch or backups (`features.local_writeback`) (AC-M07-05). Proved by `tests/unit/m07/test_writeback.py::test_ac_m07_05_git_folder_gets_a_new_branch_with_one_commit`, `::test_ac_m07_05_uncommitted_changes_refuse_and_nothing_is_touched`, `::test_ac_m07_05_plain_folder_is_backed_up_before_files_are_written`
- [x] T07-07 Slack and email notifier (`features.notifications`) (AC-M07-06). Proved by `tests/unit/m07/test_notify.py::test_ac_m07_06_slack_alert_payload`, `::test_ac_m07_06_email_alert_payload`, `::test_ac_m07_06_transport_errors_are_logged_and_ignored`

## Done when

- [x] All AC-M07 tests pass; `specs/README.md` status updated

## Notes for the other modules

- `build_delivery` is found by M05's `deliver` node (`factory.delivery.build_delivery`); the whole M05 workflow suite runs through it.
- `auto_pr` (spec, delivery builder step 5) is not a field of the M00 `Policy`, so no contract was changed: the builder reads `state["auto_pr"]` (default false). Without it the delivery page offers the push as a button.
- The worker must dispatch `JobKind.push_branch` and `JobKind.write_back` to `factory.delivery.jobs.handle_job(job, deps)` (M05 file, outside this module). Until that is wired, keep `features.github_pr` and `features.local_writeback` off.
- The notifier is built with `factory.delivery.notify.build_notifier(policy)`; `build_deps` should assign it to `Deps.notifier` (alerts) when `features.notifications` is on. Delivery summaries use `deps.notifier` when it has a `delivery` method, else build one from the environment.
- `FACTORY_BASE_URL` (optional, default `http://localhost:8000`) sets the link base in messages; `GITHUB_API_URL` (optional) points the PR call at GitHub Enterprise.


## Wiring done by M08

All three hand-offs above are wired (see "Integration gaps closed by M08" in `specs/05-orchestration/tasks.md`). `tests/unit/m07/test_wiring.py` proves `github_pr` (worker job, mocked GitHub API, local bare repository), `local_writeback` (worker job, confirmation required) and `notifications` (alert and delivery summary through a mocked Slack hook) end to end. `github_pr`, `local_writeback` and `notifications` can now be turned on.
