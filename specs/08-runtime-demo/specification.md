# M08 Runtime, benchmarks and demo: specification

## Purpose

Make the factory start with one command, measure it fairly, and make the demo and competition day repeatable.

## Scope

Docker images and compose stack, egress proxy, setup script, benchmark suite and strategy comparison runner, demo fixtures and script, competition-day runbook, README.

## Compose stack (`docker-compose.yml`)

| Service | Image | Command | Notes |
|---|---|---|---|
| `web` | `docker/factory.Dockerfile` | `python -m factory.web` | Port 8000 on 127.0.0.1 |
| `worker` | same | `python -m factory.orchestration.worker` | Talks to the broker over HTTP |
| `broker` | same | `python -m factory.sandbox.broker` | The only service with `/var/run/docker.sock` |
| `reaper` | same | `python -m factory.sandbox.reaper` | Uses the broker API, no socket |
| `egress-proxy` | tinyproxy or squid | allowlist config | Only on the internal `sandbox-egress` network plus the default network |

- Volumes: `factory-data` (`/data`: SQLite, checkpoints, deliveries, recordings, benchmarks) and `factory-workspaces` (`/workspaces`), shared by worker and broker at the same path so mounts resolve.
- Networks: `factory` (services), `sandbox-egress` (internal; install containers and the proxy), test containers use `none`, previews use an internal network with ports published on 127.0.0.1.
- Environment from `.env`. Health checks on web and broker.
- Allowlist: `registry.npmjs.org`, `pypi.org`, `files.pythonhosted.org`, `repo.maven.apache.org`, `repo1.maven.org`, `api.nuget.org`, `github.com`, `objects.githubusercontent.com`, plus the configured LLM base URL host for the worker only (the worker is on the normal network).

## Setup script (`scripts/setup.ps1` and `scripts/setup.sh`)

Checks Python 3.11+, Git, Docker; creates `.env` from `.env.example` if missing; installs the package; pulls all sandbox images for enabled profiles; builds the factory image; runs migrations; runs `pytest -m "not docker"`. Prints what is missing instead of failing silently.

## Benchmarks (`benchmarks/`)

`benchmarks/tasks.yaml`: at least four tasks with fixed sources and validation:

1. Simple bug fix on `fixtures/repos/python_fastapi` (a seeded bug, a failing test).
2. Medium feature on `fixtures/repos/node_express` (add an endpoint with two criteria).
3. Complex new app: "Employee leave management" from the template.
4. Medium feature on `fixtures/repos/python_fastapi` touching the database (new table + endpoint).

`python -m benchmarks.run [--strategies sequential,adaptive,parallel] [--provider mock|competition]` runs every task under each strategy with cache off for fairness, the same budget preset and the same validation, and writes `data/benchmarks/<timestamp>.json`: per task and strategy: calls, tokens in/out with source, cost (or null), wall time, retries, agents run/skipped, pass rate, status. Measured and estimated values are stored in separate fields.

## Demo fixtures

`fixtures/mock_llm/` responses that make all four benchmark tasks succeed end to end on the mock provider with realistic latency (`demo` mode), including one fix-loop round trip and one parked task, so the live board shows the interesting behaviour. A `record_replay` recording of one good run against a real provider is kept as a backup.

## Demo script (`docs/demo.md`)

Five minutes: (1) projects home, add a GitHub repo, onboarding progress; (2) create epic, watch the board; (3) a bug ticket appears and gets fixed; (4) delivery page with preview link and criteria table; (5) metrics and the strategy comparison page. Each step lists the exact clicks, the fallback (recorded run, screenshots), and the talking points (cost savings, autonomy, safety).

## Competition-day runbook (`docs/competition-day.md`)

1. Put the key in `.env`. 2. Copy `config/providers/competition.yaml` and fill base URL, auth, request template, response map, error map from the organisers' docs. 3. `python scripts/probe_provider.py --provider competition`. 4. Set model names and prices in `config/models.yaml`. 5. Run the benchmark bug-fix task once. 6. Switch `LLM_PROVIDER=competition`. 7. If anything fails, switch back to `mock` and use the recorded run. Includes troubleshooting for auth formats, missing usage fields and providers without a system role.

## README

What the factory is, quick start (setup script, `docker compose up`, open http://127.0.0.1:8000), development commands, links to the architecture, specs and runbooks.

## Acceptance criteria

- **AC-M08-01** `docker compose up` on a machine with Docker starts all services healthy; the web app shows the seeded or real board.
- **AC-M08-02** Only the broker container has the Docker socket (inspect the compose config in a test).
- **AC-M08-03** The install step reaches an allowlisted registry through the proxy and cannot reach a non-allowlisted host.
- **AC-M08-04** The setup script reports each missing prerequisite clearly on Windows and Linux.
- **AC-M08-05** All four benchmark tasks pass end to end on the mock provider under all three strategies.
- **AC-M08-06** The benchmark JSON keeps measured and estimated figures separate and is rendered by the comparison page (M06).
- **AC-M08-07** The demo script runs start to finish on the mock provider in under 5 minutes of wall time.
- **AC-M08-08** Following the runbook with the OpenAI-compatible preset against a stub server works without code changes.
