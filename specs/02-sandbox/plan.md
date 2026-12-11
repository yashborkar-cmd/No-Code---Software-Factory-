# M02 Sandbox and language profiles: plan

## Approach

Start with what needs no Docker (profiles, JUnit parsing, fingerprints, coverage, safety scan), then the subprocess runner (works on any machine), then the Docker runner, previews, reaper, and finally the broker service around `LocalSandbox`.

## Files

```
config/languages/{python,node,java,csharp}.yaml
factory/sandbox/profiles.py       LanguageProfile model, LanguageRegistry (detect, get, flags)
factory/sandbox/commands.py       resolve {script:test}, {entry}, package manager choice, version pick
factory/sandbox/junit.py          parse JUnit XML into counts + TestFailure
factory/sandbox/fingerprint.py    normalise + hash
factory/sandbox/coverage.py       criteria coverage from test ids
factory/sandbox/safety.py         static scan rules per language
factory/sandbox/ladder.py         validation ladder over a Runner
factory/sandbox/runners/base.py   Runner protocol: run(cmd, workspace, env, network, timeouts) -> RunResult
factory/sandbox/runners/docker_runner.py
factory/sandbox/runners/subprocess_runner.py
factory/sandbox/local.py          LocalSandbox (implements SandboxClient)
factory/sandbox/preview.py        PreviewManager, Dockerfile generation, health polling
factory/sandbox/smoke.py          run_smoke over httpx
factory/sandbox/reaper.py
factory/sandbox/broker/app.py     FastAPI service
factory/sandbox/broker/client.py  BrokerClient (implements SandboxClient)
docker/sandbox/                   optional thin images if an official image lacks a tool (e.g. jest-junit preinstalled)
fixtures/sandbox/                 sample repos per language (passing, failing, unsafe), sample JUnit XML files
tests/unit/m02/, tests/integration/m02/ (docker-marked)
```

## Dependencies

`docker` (Docker SDK for Python), `httpx`, `fastapi` + `uvicorn` (broker). No other.

## Design notes

- The runner never receives a command from outside the profile; `commands.py` builds it from the profile and the project's own manifest (e.g. `package.json` scripts).
- Node JUnit: if `jest` is in dev dependencies, add the jest-junit reporter (pre-installed in the sandbox image or via `npx --yes` through the proxy); Mocha: `--reporter mocha-junit-reporter`; otherwise parse TAP or exit code only and mark the report `unverified` details.
- Java: `mvn -q -B test` with Surefire reports in `target/surefire-reports`; Gradle: `gradle test --offline` with `build/test-results`.
- C#: `dotnet test --logger "junit;LogFilePath=/out/results.xml"` (JunitXml.TestLogger added at install if missing).
- Stall detection: stream container logs; reset a timer on each line.
- Windows hosts: mount paths via Docker Desktop; normalise to forward slashes; keep LF in generated files.
- Pre-pull images in M08's setup script; profile load warns if the image is missing locally.

## Test approach

Unit tests for parsing, scanning, detection and commands (no Docker). Docker-marked integration tests for runners, previews and reaper, skipped with a reason when Docker is absent. Subprocess runner tests need Python (always) and Node (skipped if absent).
