# M07 Delivery and integrations: tasks

## Core

- [x] T07-01 Report generator (markdown and HTML) with criteria table and metrics. Proved by `tests/unit/m07/test_report.py`
- [x] T07-02 Zip packaging with exclusions (AC-M07-01). Proved by `tests/unit/m07/test_package.py::test_ac_m07_01_zip_has_no_env_dependencies_or_caches`
- [x] T07-03 Deployment files for new apps (AC-M07-07). Proved by `tests/unit/m07/test_deploy_files.py::test_ac_m07_07_new_app_gets_all_deployment_files`
- [ ] T07-04 `build_delivery`: pass rate, labels, preview + smoke, idempotent (AC-M07-02, AC-M07-03)

- [ ] T07-04a Sensitive-data report section and outgoing secret check before zip, push and write-back (AC-M07-08)

## Flagged extras

- [ ] T07-05 GitHub branch push and PR (`features.github_pr`) (AC-M07-04)
- [ ] T07-06 Local write-back with git branch or backups (`features.local_writeback`) (AC-M07-05)
- [ ] T07-07 Slack and email notifier (`features.notifications`) (AC-M07-06)

## Done when

- [ ] All AC-M07 tests pass; `specs/README.md` status updated
