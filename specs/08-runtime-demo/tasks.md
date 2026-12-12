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

- [ ] T08-07 Benchmark tasks and fixture repositories with seeded bugs and features
- [ ] T08-08 Mock fixtures so all tasks pass on the mock provider (AC-M08-05)
- [ ] T08-09 Strategy comparison runner and results file (AC-M08-06)

## Demo and competition day

- [ ] T08-10 Demo mode latency and the fix-loop and parked-task moments
- [ ] T08-11 `docs/demo.md` and a full rehearsal under 5 minutes (AC-M08-07)
- [ ] T08-12 Recorded backup run (`features.record_replay`)
- [ ] T08-13 `docs/competition-day.md` and a stub-server rehearsal (AC-M08-08)

## Done when

- [ ] All AC-M08 tests pass; rehearsal done; `specs/README.md` status updated
