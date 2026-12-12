# M06 Web app and board: tasks

## Base

- [x] T06-01 App factory, base layout, CSS variables (light/dark), component macros — proof: tests/unit/m06/test_base.py (app, css, layout, components, lifespan)
- [x] T06-02 Auth hook `current_user()` with `AUTH_MODE` — proof: test_auth_mode_none_gives_demo_user, test_auth_mode_potato_is_a_clear_error, test_all_routes_guarded

## Pages

- [x] T06-03 Projects home and Add project form (AC-M06-02, AC-M06-03) — proof: tests/unit/m06/test_home.py (test_ac_m06_02_*, test_ac_m06_03_*)
- [x] T06-04 Board with columns, cards, markers, epic header, Needs you lane (AC-M06-01, AC-M06-10) — proof: tests/unit/m06/test_board.py (columns, cards, markers, epic header, Needs you, test_ac_m06_10_layout_is_responsive; browser check at the end)
- [x] T06-05 Ticket detail with history and usage — proof: tests/unit/m06/test_ticket.py
- [x] T06-06 Create epic form (AC-M06-02) — proof: tests/unit/m06/test_epic.py (test_ac_m06_02_*)
- [x] T06-06a Sensitive-data warning on Create epic and alert answers, `/scan` endpoint, redacted storage, "secrets masked" badge (AC-M06-11) — proof: tests/unit/m06/test_sensitive.py::test_ac_m06_11_masked_epic_never_stores_raw_values and tests/unit/m06/test_alerts.py::test_free_text_answer_with_secret_warns_then_stores_masked (alert answer box)
- [x] T06-07 Alert page and answer flow (AC-M06-06) — proof: tests/unit/m06/test_alerts.py::test_ac_m06_06_answer_enqueues_resume_and_leaves_needs_you_lane
- [x] T06-08 Delivery page with labels, preview, criteria table, diff, downloads — proof: tests/unit/m06/test_delivery.py (actions for branch/PR/write-back come in T06-15)
- [x] T06-09 Metrics pages with honest labels (AC-M06-07) — proof: tests/unit/m06/test_metrics.py::test_ac_m06_07_estimated_tokens_and_unknown_cost_are_labelled
- [x] T06-10 JSON API (AC-M06-09) — proof: tests/unit/m06/test_api.py (test_ac_m06_09_*)

## Live

- [x] T06-11 Polling partial updates (AC-M06-04) — proof: tests/unit/m06/test_live.py::test_ac_m06_04_event_appears_via_polling
- [x] T06-12 SSE stream with resume (`features.sse`) (AC-M06-04) — proof: tests/unit/m06/test_live.py (test_ac_m06_04_event_appears_via_sse_within_two_seconds, resume test, route test)

## Flagged extras

- [x] T06-13 Drag and drop priority in To do (`features.drag_drop`) (AC-M06-05) — proof: tests/unit/m06/test_drag.py (test_ac_m06_05_*); native HTML5 drag and drop, SortableJS not vendored (see static/vendor/README.md)
- [x] T06-14 Strategy comparison page (`features.strategy_comparison`) (AC-M06-08) — proof: tests/unit/m06/test_compare.py (test_ac_m06_08_*); results-file shape documented in factory/web/views_compare.py
- [x] T06-15 Delivery page actions for branch/PR and write-back (`features.github_pr`, `features.local_writeback`) — proof: tests/unit/m06/test_actions.py; contract change request logged in specs/00-foundation/tasks.md (JobKind.push_branch, write_back)

## Done when

- [x] All AC-M06 tests pass; manual check at 1280 px and 390 px; `specs/README.md` status updated — proof: `pytest -m "not docker"` 1315 passed, 1 skipped; browser check at 1280 px and 390 px, no horizontal scroll

## Fixed by M08

- The delivery page showed "Nothing yet." for the criteria table and "None recorded." for assumptions on every real delivery: `parse_report` expected a two-column table and a bare "Assumptions:" line, while M07's `report.md` has `## Assumptions` and a four-column table (Criterion, Text, Tests, Result). It reads both now. Proved by `tests/unit/m06/test_delivery.py::test_parse_report_reads_the_report_the_delivery_module_writes`; found in the compose rehearsal.
