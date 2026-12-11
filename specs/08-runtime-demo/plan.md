# M08 Runtime, benchmarks and demo: plan

## Approach

Setup script and README early (other modules need a working install); compose stack once M02's broker exists; benchmarks and demo fixtures once M05 runs end to end; runbooks last.

## Files

```
docker/factory.Dockerfile       python:3.12-slim, git, non-root user, pip install .
docker/egress-proxy/            tinyproxy.conf + allowlist filter file
docker-compose.yml
scripts/setup.ps1, scripts/setup.sh
benchmarks/tasks.yaml
benchmarks/run.py               runner, writes data/benchmarks/*.json
fixtures/repos/                 (shared with M03) seeded bugs and features for benchmarks
fixtures/mock_llm/<agent>/benchmark_*.yaml   responses for the four tasks
docs/demo.md
docs/competition-day.md
README.md
tests/integration/m08/          compose config checks, benchmark smoke on mock
```

## Design notes

- One factory image for all services keeps builds fast.
- Broker and worker must see workspaces at the same absolute path (`/workspaces`) because the broker mounts host paths into sandbox containers: when running under compose on Windows, the broker uses the named volume via `--volumes-from` or mounts by volume name rather than host path.
- Benchmark fairness: cache off, same preset, fresh workspace per run, fixed mock seed; record the factory git commit in the results.
- Keep the demo fixtures in sync with prompt versions: the mock matches on content, not on prompt version.

## Test approach

Compose file parsed and checked in a unit test (socket only on the broker, networks as specified). Benchmark runner tested on the mock provider with `FakeSandbox` in CI-like runs; full docker-marked run before the demo.
