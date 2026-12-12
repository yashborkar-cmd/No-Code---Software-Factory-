# M05 Orchestration: tasks

## Services

- [ ] T05-01 `Deps` container and fakes (`FakeSandbox`, fixture-backed agents)
- [ ] T05-02 Ticket service with templates and transition rules (AC-M05-05)
- [x] T05-03 Ledger with atomic claim: `tests/workflow/test_ledger.py`
- [x] T05-04 Workspaces: run and task copies, patch sets, snapshots: `tests/workflow/test_workspaces.py`

## Graph

- [x] T05-05 State and reducers: `tests/workflow/test_state.py`
- [x] T05-06 Graph skeleton with routing for four routes (AC-M05-02, AC-M05-03): `tests/workflow/test_graph.py` (`test_ac_m05_02_bug_fix_route_makes_at_most_two_calls`, `test_ac_m05_03_feature_route_uses_exactly_one_spec_call`)
- [x] T05-07 Task worker subgraph with safety scan and task checks: `tests/workflow/test_task_worker.py`
- [x] T05-08 Dispatch with `Send`, concurrency cap, QA criteria task in parallel (AC-M05-04): `tests/workflow/test_dispatch.py` (`test_ac_m05_04_parallel_tasks_overlap_and_qa_runs_alongside`, `test_ac_m05_04_never_more_than_the_cap`)
- [x] T05-09 Merge queue without bisect; conflicts; regression guard (AC-M05-08): `tests/workflow/test_merge_queue.py` (`test_ac_m05_08_unfixable_regression_discards_the_patch`)
- [x] T05-10 Fix loop with fingerprint early stop and parking (AC-M05-06): `tests/workflow/test_fix_loop.py` (`test_ac_m05_06_*`)
- [x] T05-11 Review node and blocking-issue handling: `tests/workflow/test_review.py`
- [x] T05-12 Deliver node calling M07; pass rate; run status (AC-M05-01): `tests/workflow/test_deliver.py` (`test_ac_m05_01_new_app_runs_end_to_end_and_every_ticket_closes`)
- [x] T05-13 Budget stop and partial delivery (AC-M05-09): `tests/workflow/test_budget.py` (`test_ac_m05_09_budget_exhaustion_mid_run_delivers_partial`)
- [x] T05-14 Agent-owned failure handling table (violation, unsafe, unverified, analysis-only): `tests/workflow/test_failure_handling.py` (violation, unverified), `test_review.py::test_unfixable_security_issue_delivers_unsafe`, `test_graph.py::test_analysis_only_route_plans_without_code`

## Alerts

- [x] T05-15 Alert service with dedupe, deadlines, defaults: `tests/workflow/test_alerts.py`
- [x] T05-16 Alert 7 interrupt and resume (AC-M05-10): `tests/workflow/test_alert7.py` (`test_ac_m05_10_*`)
- [x] T05-17 Alert 4 pause and resume from checkpoint (AC-M05-11): `tests/workflow/test_alert4.py` (`test_ac_m05_11_*`)
- [x] T05-18 Alert 10 at delivery (AC-M05-12): `tests/workflow/test_alert10.py` (`test_ac_m05_12_low_pass_rate_raises_alert_10_and_labels_needs_review`)

## Runtime

- [x] T05-19 Strategies: sequential, adaptive, parallel (AC-M05-14): `tests/workflow/test_strategies.py` (`test_ac_m05_14_same_task_same_validation_for_every_strategy`)
- [x] T05-20 Worker process with job claim, resume after restart (AC-M05-13): `tests/workflow/test_worker.py` (`test_ac_m05_13_killed_worker_resumes_after_restart`); entry point smoke-run with the mock provider

## Flagged extras

- [x] T05-21 Bisect in the merge queue (`features.bisect`) (AC-M05-07): `tests/workflow/test_bisect.py` (`test_ac_m05_07_bisect_finds_the_breaking_task_among_three`)

## Done when

- [x] All AC-M05 tests pass; workflow tests green on the mock provider; `specs/README.md` status updated

## Notes

- All M05 tests live in `tests/workflow/` (unit-level service tests included), as agreed for this module; 99 tests, 2 of them docker-marked (`test_docker_e2e.py`: new app and bug fix with the real sandbox, both passing on Docker 29.10).
- M07 is not built yet: `deliver` calls `factory.delivery.build_delivery` when it exists, otherwise `orchestration/delivery.py` writes `report.md` and `project.zip` (no preview, no outward action).
- A task blamed after its merge (integration or review) keeps its merged code when the fix loop stops (ledger `done`, comment on the ticket); only a task whose patch was discarded in the merge queue is parked.
- With `features.bisect` on, queued tasks merge together and are checked once; bisect runs only on failure.
- No contract change was needed.

## Integration gaps closed by M08

- The worker (`factory/orchestration/worker.py`) now dispatches `JobKind.push_branch` and `JobKind.write_back` to `factory.delivery.jobs.handle_job`, and raises (so the job is marked `failed`) for any job kind it does not know instead of marking it done. Proved by `tests/unit/m07/test_wiring.py::test_worker_runs_a_push_branch_job_and_opens_the_pr`, `::test_worker_runs_a_write_back_job_only_when_confirmed` and `::test_worker_fails_an_unknown_job_kind_instead_of_marking_it_done`.
- `build_deps` sets `Deps.notifier` from `factory.delivery.notify.build_notifier(policy, settings)` when `features.notifications` is on (`::test_build_deps_sets_the_notifier_only_when_the_flag_is_on`).
