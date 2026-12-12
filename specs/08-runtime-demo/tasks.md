# M08 Runtime, benchmarks and demo: tasks

## Setup

- [x] T08-01 `scripts/setup.ps1` and `setup.sh` with prerequisite checks (AC-M08-04). Proved by `tests/integration/m08/test_setup_scripts.py` (`test_ac_m08_04_setup_sh_reports_each_missing_prerequisite`, `test_ac_m08_04_setup_ps1_reports_each_missing_prerequisite`; the scripts run with an empty PATH). `--check` / `-Check` only checks prerequisites.
- [ ] T08-02 README quick start and development commands

## Runtime

- [x] T08-03 Factory Dockerfile. Proved by `tests/integration/m08/test_dockerfile.py`; `docker build --target dev` verified on Docker 29.10 (the `dev` target is what the rehearsal uses to run pytest.)
- [x] T08-04 Compose stack with networks and volumes; socket only on the broker (AC-M08-01, AC-M08-02). Proved by `tests/integration/m08/test_compose.py` (compose parsed: socket only on the broker, networks, volumes, health checks, loopback-only port) and `tests/unit/m02/test_compose_support.py` (broker-side changes the stack needs: named-volume mounts, `/reap`, broker-backed `build_deps`). The live `docker compose up` run is in the rehearsal.
- [x] T08-05 Egress proxy with allowlist (AC-M08-03). Proved by `tests/integration/m08/test_compose.py::test_ac_m08_03_*` (docker-marked, real tinyproxy image: `pypi.org` reachable through it, `example.com` refused, no way out of the internal network without it) and `test_compose_support.py::test_ac_m08_03_install_steps_are_pointed_at_the_proxy`.
- [x] T08-06 Image pre-pull for enabled language profiles. `scripts/pull_images.py` (called by both setup scripts; `--list` needs no Docker). Proved by `tests/integration/m08/test_pull_images.py`.

## Benchmarks

- [x] T08-07 Benchmark tasks and fixture repositories with seeded bugs and features. `benchmarks/tasks.yaml` (four tasks with fixed sources, requests and validation: route, changed files, required text; the bug fix also has a test that fails on the seeded bug) and `benchmarks/tasks.py`. Proved by `tests/integration/m08/test_benchmarks.py::test_at_least_four_tasks_with_the_specified_sources_and_validation` and `::test_the_seeded_bug_has_a_failing_test_before_the_fix`. The shared `fixtures/repos/` projects were not changed (M03 to M05 tests depend on them).
- [x] T08-08 Mock fixtures so all tasks pass on the mock provider (AC-M08-05). `fixtures/mock_llm/*/benchmark_*.yaml` (see the table in `fixtures/mock_llm/README.md`). Proved by `test_benchmarks.py::test_ac_m08_05_all_four_tasks_pass_under_all_three_strategies` (12 runs, all `done` and validated).
- [x] T08-09 Strategy comparison runner and results file (AC-M08-06). `benchmarks/run.py` (`python -m benchmarks.run`), `benchmarks/runner.py`. Cache off for every strategy (`NoCacheGateway`), same preset, fresh workspace and database per cell, fixed mock seed, factory commit recorded. Measured and estimated tokens in separate fields; an unknown cost is `null`. Proved by `test_benchmarks.py::test_ac_m08_06_the_comparison_page_renders_the_results` and the token and cost tests above it. With the fake sandbox the file says no test was executed.

## Demo and competition day

- [x] T08-10 Demo mode latency and the fix-loop and parked-task moments. `config/providers/mock_demo.yaml` (latency 250 to 900 ms, fixed seed 7) and `fixtures/mock_llm/*/demo_summary*.yaml` (fixed after one retry) and `demo_calendar*.yaml` (parked, run `failed`, alert 10). Proved by `tests/integration/m08/test_demo_mode.py` (fake sandbox with scripted failures, all three strategies) and by the live run against Docker (summary: done in about 100 s, calendar: parked with alert 10). A first design with both endpoints in one epic was dropped: the integration check blamed the wrong task when two tasks edit `app/main.py`.
- [ ] T08-11 `docs/demo.md` and a full rehearsal under 5 minutes (AC-M08-07)
- [x] T08-12 Recorded backup run (`features.record_replay`). `config/providers/replay_demo.yaml`, `fixtures/recordings/mock/` (14 exchanges: the four tasks, strategy parallel; **recorded on the mock provider, not a real one**, see `fixtures/recordings/README.md`) and `python -m benchmarks.run --record-to DIR` to record a real run on competition day. Proved by `tests/integration/m08/test_record_replay.py`.
- [x] T08-13 `docs/competition-day.md` and a stub-server rehearsal (AC-M08-08). `docs/competition-day.md` (the seven steps, a table of what to copy from the organisers' docs, troubleshooting) and `scripts/stub_llm_server.py` (an OpenAI-compatible stub that answers from the recorded run; `--no-usage` for providers without token counts). Proved by `tests/integration/m08/test_competition_runbook.py` (AC-M08-08: preset copied to `competition.yaml`, probe, model names and prices, the benchmark bug fix through HTTP; prices left null keep cost unknown; no usage gives estimated tokens; a wrong key is reported and never printed).

## Done when

- [ ] All AC-M08 tests pass; rehearsal done; `specs/README.md` status updated
