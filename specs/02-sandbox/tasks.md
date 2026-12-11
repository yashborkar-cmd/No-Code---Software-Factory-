# M02 Sandbox and language profiles: tasks

Tick each task when its tests pass. Note the proving test after the task.

## Profiles and parsing (no Docker)

- [x] T02-01 Profile model, registry, detection, feature flags (AC-M02-01). Proved by `tests/unit/m02/test_profiles.py` (`test_ac_m02_01_*`). Decisions: `LanguageRegistry(config_dir, features)` reads `<config_dir>/languages/*.yaml` (default `FACTORY_CONFIG_DIR`); `get(id)` raises `ConfigError` for an unknown or flagged-off profile, `has(id)` tests; detection checks `files_any` in the root and `globs_any` in the root and one level down; when several profiles match, the lowest `priority` wins (java/csharp before python before node); compile and import are lists of variants (first match wins) with `when_file`, `when_dep`, `when_script` conditions
- [x] T02-02 `python.yaml` and `node.yaml` profiles; command resolution and package manager choice. Proved by `tests/unit/m02/test_commands.py`. Decisions: `CommandBuilder(profile, workspace, target)` renders templates with `{work}`, `{out}`, `{pathsep}`, `{entry}`, `{asgi_app}`, `{port}`, `{test_filter}`, `{junit_args}` and `{script:NAME}` (the package manager's run command, only if the script exists); a missing value skips the step, an unknown placeholder is a `ConfigError`; test ids are the only caller values in a command and are validated and shell-quoted (`sh` or `cmd`); Python installs into `{work}/.factory/deps` with `--only-binary=:all:` (no package build code runs) and only from `requirements.txt`; image version from `.python-version`, `.nvmrc` or `package.json#engines.node`, accepted only if it is digits and dots; `ProjectProfile` command strings are never executed: M02 always builds commands from the registry profile
- [x] T02-03 JUnit parser with fixtures from pytest, jest-junit, Surefire, dotnet (AC-M02-03). Proved by `tests/unit/m02/test_junit.py` (`test_ac_m02_03_*` over `fixtures/sandbox/junit/{pytest,jest-junit,surefire,dotnet}.xml`). Decisions: counts come from the test cases, not suite attributes; duration is the sum of case times; test id is `classname::name`, or `name` alone when the class name repeats it (jest-junit); file and line come from the trace (pytest location line, Python traceback, `.cs:line N`, `(X.java:N)`, `file.js:N:M`), preferring the frame on the test's own line, with `/work/` stripped; message and trace tail go through `core/redaction.py`; `parse_results` also returns per-case status for coverage; broken or oversized XML raises `SandboxError`
- [x] T02-04 Failure fingerprinting (AC-M02-04). Proved by `tests/unit/m02/test_fingerprint.py` (`test_ac_m02_04_*`: POSIX, macOS and Windows temp paths, timestamps, UUIDs, hex addresses). `fingerprint = sha1(test_id + "\n" + normalised message)`, full hex; numbers become `N`, whitespace collapses
- [x] T02-05 Criteria coverage mapping (AC-M02-10). Proved by `tests/unit/m02/test_coverage.py` (`test_ac_m02_10_*`). Decisions: the match needs a non-alphanumeric before `ac` and no digit after `n` (so `trac_1` and `AC-1` vs `ac_12` are told apart); a criterion fails if any covering test failed or errored, passes if every covering test that ran passed, and is `untested` when only skipped tests cover it; `run_checks` has no criteria list, so `LocalSandbox.run_checks` takes an optional `criteria_ids` and `apply_criteria(report, ids)` lets M05 add the untested ones
- [x] T02-06 Static safety scan for four languages (AC-M02-09). Proved by `tests/unit/m02/test_safety.py` (`test_ac_m02_09_*` over `fixtures/sandbox/unsafe/{python,node,java,csharp}`, each tagged line must be flagged with its rule; `fixtures/sandbox/unsafe/clean` gives no issue). Decisions: language per file comes from its extension, the `language` argument covers files without a known one; rule matches are `blocking`, absolute paths outside the project are `major`; secrets come only from `core/redaction.scan` and the issue carries kind and fingerprint, never the value; a changed path that leaves the workspace is a blocking `path_escape`; binary and files over 512 KB are skipped. Known M00 gap (not changed here): the redactor does not flag a bare `password = "..."` or `Password = "..."` (its name pattern needs a character before `password`), so the C# fixture uses `SmtpPassword`

## Execution

- [x] T02-07 Runner protocol and subprocess runner with scrubbed env and timeouts (AC-M02-08). Proved by `tests/unit/m02/test_subprocess_runner.py` (`test_ac_m02_08_*`: output and exit code, cwd, scrubbed env with `LLM_API_KEY`/`GITHUB_TOKEN` absent, HOME and temp inside the workspace, total and stall timeouts raise `SandboxViolation`, child processes killed). The end-to-end part of AC-M02-08 (Python and Node samples through `LocalSandbox`) is in T02-12. Decisions: `Runner.run(RunSpec, workspace, out_dir) -> RunResult`, where `RunSpec` holds the command, env, image, network, timeouts, labels and cache volume; the environment starts empty (PATH is only the profile tools' folders plus system folders, and on Windows the handful of variables programs need to start); `python` resolves to the factory's own interpreter; Windows runs commands through `cmd.exe`, POSIX through `sh` with its own session, CPU/memory/file-size rlimits and a process-group kill; a stall (no output for `sandbox_stall_s`) counts as a time limit and raises `SandboxViolation`; output keeps the last 256 KB
- [x] T02-08 Validation ladder (AC-M02-05). Proved by `tests/unit/m02/test_ladder.py` (`test_ac_m02_05_*`, scripted fake runner). Decisions: levels run in the fixed order compile, import, lint, contract, acceptance whatever order they are asked in; `preview` is not a `run_checks` level (it is `start_preview`), and a request with no runnable level raises `SandboxError`; a level with no command for the project is attempted but runs nothing; compile and import failures are one `errors` entry with the file and line found in the output; lint fails only on findings whose code matches the profile's `blocking` prefixes, and a missing lint tool passes the level over with a warning; contract runs the test command with the profile's `contract_filter`, acceptance runs it with the `test_ids`, and the report counts come from the last test run; a non-zero exit with no JUnit file is never a pass; coverage comes from the JUnit cases plus the given `criteria_ids`; the host tools for the subprocess fallback travel in `RunSpec.tools`
- [ ] T02-09 Docker runner: limits, no network, stall timeout, labels (AC-M02-06)
- [ ] T02-10 Install step with cache, proxy or open-network fallback
- [ ] T02-11 Violation detection: OOM, pids, timeout (AC-M02-07)
- [ ] T02-12 `LocalSandbox` implementing `SandboxClient`; sample projects pass and fail correctly (AC-M02-02)

## Previews

- [ ] T02-13 Dockerfile generation from profile; preview start, health polling, TTL (AC-M02-11)
- [ ] T02-14 HTTP smoke runner from endpoints (AC-M02-11)
- [ ] T02-15 Reaper (AC-M02-13)

## Broker

- [ ] T02-16 Broker service and `BrokerClient`; request validation (AC-M02-12)

## Flagged extras

- [ ] T02-17 `java.yaml` profile (Maven and Gradle) behind `features.java_profile` (AC-M02-01, AC-M02-02)
- [ ] T02-18 `csharp.yaml` profile behind `features.csharp_profile` (AC-M02-01, AC-M02-02)

## Done when

- [ ] All AC-M02 tests pass (docker-marked ones on a machine with Docker); `specs/README.md` status updated
