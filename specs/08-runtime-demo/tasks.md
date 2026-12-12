# M08 Runtime, benchmarks and demo: tasks

## Setup

- [x] T08-01 `scripts/setup.ps1` and `setup.sh` with prerequisite checks (AC-M08-04). Proved by `tests/integration/m08/test_setup_scripts.py` (`test_ac_m08_04_setup_sh_reports_each_missing_prerequisite`, `test_ac_m08_04_setup_ps1_reports_each_missing_prerequisite`; the scripts run with an empty PATH). `--check` / `-Check` only checks prerequisites.
- [x] T08-02 README quick start and development commands. `README.md`; proved by `tests/integration/m08/test_docs.py` (commands, services and linked files exist).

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
- [x] T08-11 `docs/demo.md` and a full rehearsal under 5 minutes (AC-M08-07). `docs/demo.md` (six steps with clicks, talking points, fallbacks, known limits). Proved by `tests/integration/m08/test_docs.py` (the demo's request texts are the ones the fixtures answer) and the rehearsal log below (AC-M08-07: about 2.5 minutes of machine time for steps 1 to 6, 5 minutes with narration).
- [x] T08-12 Recorded backup run (`features.record_replay`). `config/providers/replay_demo.yaml`, `fixtures/recordings/mock/` (14 exchanges: the four tasks, strategy parallel; **recorded on the mock provider, not a real one**, see `fixtures/recordings/README.md`) and `python -m benchmarks.run --record-to DIR` to record a real run on competition day. Proved by `tests/integration/m08/test_record_replay.py`.
- [x] T08-13 `docs/competition-day.md` and a stub-server rehearsal (AC-M08-08). `docs/competition-day.md` (the seven steps, a table of what to copy from the organisers' docs, troubleshooting) and `scripts/stub_llm_server.py` (an OpenAI-compatible stub that answers from the recorded run; `--no-usage` for providers without token counts). Proved by `tests/integration/m08/test_competition_runbook.py` (AC-M08-08: preset copied to `competition.yaml`, probe, model names and prices, the benchmark bug fix through HTTP; prices left null keep cost unknown; no usage gives estimated tokens; a wrong key is reported and never printed).

## Done when

- [x] All AC-M08 tests pass; rehearsal done; `specs/README.md` status updated

| AC | Proved by |
|---|---|
| AC-M08-01 | The rehearsal (`docker compose up --build`: five services up, broker and web healthy, board at http://127.0.0.1:8000). No automated test: it would build images and take the ports. |
| AC-M08-02 | `tests/integration/m08/test_compose.py::test_ac_m08_02_*` (the compose file is parsed: socket only on the broker, reaper without volumes) |
| AC-M08-03 | `test_compose.py::test_ac_m08_03_*` (docker-marked, real proxy image: allowlisted host reachable through it, another refused, no way out without it) and `tests/unit/m02/test_compose_support.py::test_ac_m08_03_*` (install steps get the proxy environment) |
| AC-M08-04 | `tests/integration/m08/test_setup_scripts.py::test_ac_m08_04_*` (both scripts, empty `PATH`) |
| AC-M08-05 | `tests/integration/m08/test_benchmarks.py::test_ac_m08_05_*` (4 tasks x 3 strategies) |
| AC-M08-06 | `test_benchmarks.py::test_ac_m08_06_*` and the token and cost tests beside it |
| AC-M08-07 | The rehearsal log below (about 2.5 minutes of machine time for the six steps) and `test_docs.py` |
| AC-M08-08 | `tests/integration/m08/test_competition_runbook.py::test_ac_m08_08_*` |

Running the Docker-marked M02 tests while the compose stack is up fails three assertions that expect the install network to be `open` (the stack creates the `factory-egress` network, so installs use `proxy`, and they pass). Run them with `docker compose down` first.

## Rehearsal log (2026-12-12)

Windows 11, Docker Desktop (Docker 29.10), provider `mock_demo`, real sandbox through the broker, flags from `scripts/demo_flags.py on`. Fresh volumes (`docker compose down -v`), warm package cache and images.

| What | Result |
|---|---|
| `scripts/setup.ps1` | Prerequisites found, `.env` created, package installed, images pulled, factory image built, database migrated. The final `pytest -m "not docker"` step **fails on this host**: an Application Control policy blocks the native `meteorjson` DLL that `langgraph` imports, so test collection errors out before any test runs. The same tests pass inside the `dev` image. |
| `docker compose up --build` | All five services up; broker and web healthy; reaper calling `POST /reap` every minute; no Docker socket anywhere but the broker. |
| 1. Add project (local folder), onboarding | Python / fastapi detected, baseline 2 passed (the install went through the egress proxy). About 20 s warm, about 70 s the first time. |
| 2 and 3. Summary epic (feature, fix loop) | `done`, pass rate 100%, 4 calls, bug ticket created and resolved, 1 retry. About 110 s in parallel with the next run. |
| 5. Calendar epic (parked task, alert) | Task parked after the same failure repeated, run `failed` (nothing could be merged), delivery labelled `needs_review` and `partial`, alert 10 ("0% is below 80%"), answered with `needs_review` in the browser. About 80 s. |
| 4. Delivery page | Criteria table, assumptions and diff shown (after the `parse_report` fix); preview URL answered `/summary` and `/docs` from the host. |
| 6. Metrics and `/compare` | Metrics page showed tokens as reported by the provider, cost `unknown`. Compare page rendered `data/benchmarks/*.json` (written by `python -m benchmarks.run --latency demo` inside the worker container, 35 s): sequential 19 calls, adaptive 14, parallel 14. |
| Bug fix epic ("The leave balance goes negative ...") | `done`, 1 call, preview up. About 60 s. |
| New app epic (leave management, from the template) | `done`, 6 calls, pass rate 100%, preview up: page served, `POST /leaves` gave 3 working days, `/leaves/balance/ana` answered. About 100 s. |
| Wall time, steps 1 to 6 | About 2 minutes 30 seconds from "Add project" to the end of the metrics page (the two long runs overlap), measured while driving the browser. |

Problems found and fixed during the rehearsal: `.env.example` with an empty `ALERT_EMAIL_SMTP_PORT=` crashed every service at start-up (M00 `Settings`); the broker (root, capabilities dropped) could not write into the data volume (`DAC_OVERRIDE` for the broker only); the test container could not write the junit output as another user (out folder mode); preview health checks from inside the broker container (`FACTORY_PREVIEW_CONNECT_HOST`); the reaper failed when a container vanished mid-pass; the delivery page did not read M07's report format (M06).

Not covered: Linux and macOS hosts (setup.sh is tested only with an empty `PATH` and with Python on the `PATH` from Git Bash); Docker-marked M05 end-to-end tests could not run on this host (see the final notes in `specs/README.md`); GitHub and Slack/SMTP only against mocked transports.
