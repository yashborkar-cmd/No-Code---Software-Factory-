# M02 Sandbox and language profiles: specification

## Purpose

Run untrusted generated code safely and turn the results into a `TestReport`. Support every language through configuration (language profiles). Build and run local previews of generated apps. Only this module talks to Docker.

## Scope

`factory/sandbox/`: language profiles, Docker runner, subprocess fallback, validation ladder, JUnit XML parser, criteria coverage mapping, static safety scan, preview manager, HTTP smoke runner, reaper, broker service and client.

## Language profiles (`config/languages/*.yaml`)

```yaml
id: node
detect: {files_any: [package.json]}
image: node:20-bookworm-slim
package_managers:              # chosen by lockfile present
  - {lockfile: pnpm-lock.yaml, install: "corepack enable && pnpm install --frozen-lockfile --ignore-scripts"}
  - {lockfile: yarn.lock, install: "corepack enable && yarn install --frozen-lockfile --ignore-scripts"}
  - {lockfile: package-lock.json, install: "npm ci --ignore-scripts"}
  - {lockfile: null, install: "npm install --ignore-scripts"}
version_from: [.nvmrc, package.json#engines.node]
compile: "node --check {entry} || npx --no-install tsc --noEmit"   # per profile; optional
lint: null                       # optional, e.g. "npx --no-install eslint ."
test: "{script:test}"            # the repo's own test script
junit: {env: {JEST_JUNIT_OUTPUT_DIR: /out}, extra_args: "--reporters=default --reporters=jest-junit", path: /out/*.xml}
start: "{script:start}"
port_env: PORT
health_paths: [/health, /]
cache_dir: /root/.npm
feature_flag: null               # java_profile / csharp_profile for those two
```

Profiles shipped: `python` (pip, pytest `--junitxml`, ruff, compileall), `node` (above), `java` (Maven or Gradle, Surefire XML; flag `java_profile`), `csharp` (dotnet restore/build/test with a JUnit logger; flag `csharp_profile`). A profile behind an off flag is treated as missing (analysis-only).

`LanguageRegistry.detect(workspace) -> LanguageProfile | None` and `LanguageRegistry.get(id)`.

M03 uses the profile to fill `ProjectProfile` commands; M02 executes them.

## Validation ladder

`run_checks(workspace, profile, levels, test_ids=None) -> TestReport` runs, in order, only the requested levels, and stops at the first failing level:

1. `compile` (and `import` for Python): syntax and type-check where the profile defines it.
2. `lint`: only if the profile defines it; lint errors marked blocking by the profile fail the level, warnings do not.
3. `contract` / `acceptance`: the test command, optionally filtered to `test_ids`.

`level_reached` is the last level attempted. Failures are parsed into `TestFailure`s with stable fingerprints.

## Execution

### Install step

Dependencies install in a separate container step before tests, with the project workspace mounted and a per-project cache volume. Network: an internal network whose only exit is an allowlist proxy (npm registry, PyPI, Maven Central, NuGet, GitHub release hosts) provided by M08's compose stack. If the proxy is not available, the install uses the default bridge network with install scripts disabled (`--ignore-scripts`, etc.) and the report records `install_network: "open"`. The install result is cached by lockfile hash.

### Test container (Docker)

`network_mode="none"`, `mem_limit` (default 1 GB), `nano_cpus` (default 1 CPU), `pids_limit` 256, `read_only=True` with tmpfs `/tmp`, `user` non-root where the image allows, `cap_drop=["ALL"]`, `security_opt=["no-new-privileges"]`, workspace mounted read-write at `/work`, output dir mounted at `/out`, total timeout and a stall timeout (no output for `sandbox_stall_s`). Labels: `factory.kind=test`, `factory.project`, `factory.run`, `factory.ticket`.

### Subprocess fallback

When Docker is unavailable (`SandboxUnavailable` from the Docker client) and the host has the profile's toolchain: run the same commands in the workspace with a scrubbed environment (no secrets, `HOME` inside the workspace), the same timeouts, and `isolation="subprocess"` in the report. The web app shows "reduced isolation" for such runs. If neither is possible, raise `SandboxUnavailable`.

### Violations

A run killed for memory, process count or time limits, or one that tried to write outside `/work` and `/out`, raises `SandboxViolation` with the reason. The orchestrator quarantines and regenerates once (M05).

## Results

- `junit.parse(paths) -> (counts, failures)` for JUnit XML from all four ecosystems (pytest, jest-junit, Surefire, dotnet JUnit logger).
- `TestFailure.fingerprint = sha1(test_id + normalised message)`: numbers, hex addresses, temp paths and timestamps are normalised away.
- `trace_tail`: last 30 lines.
- Criteria coverage: a test covers `AC-n` when its id or name contains `AC-n`, `ac_n` or `AC_n` (case-insensitive). Each criterion is `pass`, `fail` or `untested`.

## Static safety scan (`safety.py`)

`scan(workspace, language, changed_files) -> list[ReviewIssue]` before any execution. Blocking patterns per language, for example: Python `os.system`, `subprocess` with `shell=True`, `eval`, `exec`, `pickle.loads` on input; Node `child_process`, `eval`, `new Function`; Java `Runtime.getRuntime().exec`, `ProcessBuilder`; C# `Process.Start`. Plus hard-coded secrets (key patterns), and absolute paths outside the project. Results feed the Code Reviewer and the "unsafe" label.

## Previews (`preview.py`)

`start_preview(workspace, profile, run_id) -> PreviewHandle`:

1. Use the project's `Dockerfile` if present; otherwise generate one from the profile (base image, install, build, start command).
2. Build without network access to anything but the allowlist proxy.
3. Run on an internal Docker network, publish the app port on `127.0.0.1:<random port>`, same resource limits, labels `factory.kind=preview`.
4. Poll `health_paths` until 2xx or 60 s; on failure collect the last 100 log lines and raise `SandboxError`.
5. Record the preview with `expires_at = now + preview_ttl_s`. At most `max_previews` alive; the oldest is stopped first.

`run_smoke(handle, endpoints: list[Endpoint]) -> TestReport` calls each endpoint over HTTP with sample data and checks status codes and response shape; criteria coverage comes from each endpoint's `criteria_ids`. Language-independent.

## Reaper (`reaper.py`)

Every 60 s: stop previews past `expires_at`; remove containers labelled `factory.*` whose run is finished or unknown; delete task workspaces of finished runs older than a day. Idempotent.

## Broker (`broker/`)

A small FastAPI service (`python -m factory.sandbox.broker`), the only process with the Docker socket. Endpoints: `POST /checks`, `POST /previews`, `DELETE /previews/{id}`, `POST /smoke`, `GET /health`. It accepts only profile ids from `config/languages/` and paths under the workspaces root; it never runs a command string supplied by the caller. `BrokerClient` implements `SandboxClient` over HTTP. `LocalSandbox` implements it in-process (used in tests and single-process development).

## Acceptance criteria

- **AC-M02-01** Detection picks python, node, java and csharp from sample repos; java and csharp are ignored when their flags are off.
- **AC-M02-02** A passing and a failing sample project per enabled language produce correct `TestReport` counts and failures (docker-marked tests).
- **AC-M02-03** JUnit parser handles sample XML from pytest, jest-junit, Surefire and the dotnet logger (no Docker needed).
- **AC-M02-04** Fingerprints are equal for the same failure across runs with different temp paths and timestamps.
- **AC-M02-05** The ladder stops at the first failing level and reports `level_reached`.
- **AC-M02-06** Test containers run with no network, read-only root, dropped capabilities and limits (inspect the container config).
- **AC-M02-07** A fork bomb or memory hog sample is killed and raises `SandboxViolation`.
- **AC-M02-08** With Docker unavailable, the subprocess fallback runs Python and Node samples and reports `isolation="subprocess"`.
- **AC-M02-09** The safety scan flags each blocking pattern in fixtures for all four languages.
- **AC-M02-10** Criteria coverage maps `AC-n` test names correctly, including untested criteria.
- **AC-M02-11** A sample FastAPI app and a sample Express app (in `fixtures/sandbox/`) start as previews, pass health checks and smoke tests, and are removed after TTL.
- **AC-M02-12** The broker rejects unknown profile ids, paths outside the workspaces root, and any request carrying a command string.
- **AC-M02-13** The reaper removes orphaned labelled containers and expired previews.
