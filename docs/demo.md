# Demo script (5 minutes)

The factory turns a plain-language request into tested code on a Jira-style board. Everything
below runs on the **mock provider** with the **real Docker sandbox**: the code is really written,
installed, tested and started; only the model's answers come from fixtures
(`fixtures/mock_llm/*/demo_*.yaml`, `benchmark_*.yaml`).

## Before you start (not part of the 5 minutes, about 3 minutes)

1. Docker running. In the repository root:

   ```powershell
   scripts\setup.ps1            # first time only (sh scripts/setup.sh on Linux and macOS)
   python scripts/demo_flags.py on
   ```

   In `.env` set `LLM_PROVIDER=mock_demo` (the mock with a quarter to one second of latency per
   call, so the board visibly works), then:

   ```powershell
   docker compose up -d --build
   docker compose ps            # broker and web say "healthy"
   docker compose run --rm --no-deps worker python -m benchmarks.run --latency demo --output-dir /data/benchmarks
   ```

   (Git Bash on Windows rewrites `/data/...`: prefix the line with `MSYS_NO_PATHCONV=1`.) The last
   command runs the four benchmark tasks under three strategies (about 35 seconds) and writes the
   file the comparison page shows.
2. Open http://127.0.0.1:8000 in a browser. The Projects page is empty. Keep a second tab on
   `/compare` for step 6.
3. Have these texts ready to paste:

   - **Summary (the fix-loop):** `Add leave summary: an endpoint GET /summary that counts leave requests by status.`
   - **Calendar (the parked task):** `Add a leave calendar: an endpoint GET /calendar/leaves.ics that exports approved leave as an iCalendar file.`
   - **New app:** `Build an employee leave management app: employees request leave for a date range, managers approve or reject requests, and each employee can see their remaining leave days out of 20.`

The stack allows two epics at once, so the steps below start the long runs early and talk while
they work.

## The script

### 1. Projects home and onboarding (0:00 to 0:30)

*Click:* **Add project**. Name `Leave tracker`, key `LM`, source **Local folder**, folder
`/app/fixtures/repos/python_fastapi`, **Add project and onboard**. (A GitHub repository works the
same way: choose **GitHub repository** and paste a URL; the worker clones it.)

*You see:* the project board and an "Onboarding" panel: copy the source, detect language
(python / fastapi), index the code, run the baseline tests in the sandbox. About 20 seconds.

*Say:* "No AI is used to read the project. The factory detects the language, builds a code index
and runs the existing tests first, so later it can tell whether a change broke something."

*Fallback:* if onboarding hangs, `docker compose logs worker`; the recorded run and screenshots
are in step "If something goes wrong" below.

### 2. Create epics and watch the board (0:30 to 1:30)

*Click:* **Create epic**, paste the **Summary** text, leave Budget *Balanced* and Strategy
*Parallel*, **Create epic**. Do the same with the **Calendar** text (a second epic runs beside the
first).

*You see:* the epic with a progress bar, then tickets appear in **To do** (the stories and the
design from the analyst and architect, one task), tasks move to **In progress** and **In review**.
Tokens and attempts show on each card.

*Say:* "One request in, tickets out. Agents never move tickets: the orchestrator does, from test
results. Autonomy: nobody is asked anything."

### 3. A bug ticket appears and is fixed (1:30 to 2:30)

*Watch the Summary epic.* The developer's first answer is wrong on purpose (an empty store gives
`{}`). QA's criteria test fails, a **Bug** ticket `tests.test_summary_criteria::test_ac_1_...
fails` appears under **To do**, the task goes back to **In progress** with attempts 2, and the bug
turns **Resolved** when the test passes.

*Click:* the bug ticket, then the task: show the history and the failure that was fed back.

*Say:* "A fix gets only the failing test, not the whole project: that is where the token saving
comes from. Status changes come from test results, never from a model saying it is done."

### 4. Delivery: preview and criteria table (2:30 to 3:15)

*Click:* **delivery** on the Summary epic.

*You see:* **Done**, pass rate **100%**, a **Preview** link (a real container on localhost, open
it and call `/summary`, `/docs`), the criteria table (every acceptance criterion with the tests
that prove it), assumptions, the diff of changed files, and **Download zip / report**.

*Say:* "Safety: the generated code ran in a container with no network, a read-only file system and
resource limits. Nothing was deployed; the preview is local and expires."

### 5. A parked task and one alert (3:15 to 4:15)

*Watch the Calendar epic* (started in step 2). Its developer answer returns plain text instead of
`text/calendar`; the fix repeats the same failure, so the factory **parks** the task instead of
burning tokens on a third try (marker **Parked**). A **Needs you** panel shows **Alert 10**:
"Acceptance-criteria pass rate 0% is below 80%".

*Click:* **Answer**, choose `needs_review`, **Send answer**.

*Say:* "Humans are only alerted for three things: provider failure, a high-impact ambiguity and a
low pass rate at delivery. Everything else has a safe default; this one delivers, labelled
*needs review*, and says exactly what failed."

### 6. Metrics and the strategy comparison (4:15 to 5:00)

*Click:* **Metrics** (calls, tokens with their basis, cost, per agent), then **Compare**.

*You see:* for the four benchmark tasks under three strategies: calls, tokens, time, retries and
pass rate. Sequential (every agent, one task at a time) makes about 19 calls; adaptive and
parallel skip the agents the route does not need and make about 14; parallel is fastest.

*Say:* "Cost savings: the bug fix needs one call, not four, because rules, not a model, decide the
route. Measured and estimated tokens are never added together, and an unknown price stays
*unknown*. These numbers come from the mock provider's counts; on competition day the same page
shows the real API's."

### Optional: the new app (if time allows)

Add a project, source **New project**, name `Leave app`, then **Create epic** with the **New app**
text. It builds from the FastAPI + SQLite + pytest template with a web page and runs for about two
minutes; open the preview and use the page.

## Talking points

- **Cost:** rules before models; one combined requirements and architecture call; edit blocks and
  failing-test context for fixes; budgets checked before every call; a cache for deterministic
  calls; a parked task stops spending.
- **Autonomy:** one human step (the request). Three alert kinds. Everything else retries, fixes,
  parks or delivers labelled.
- **Safety:** generated code is untrusted: container, no network, limits. Only the sandbox broker
  touches Docker. Secrets are masked before any prompt. Nothing is deployed, merged or pushed
  unless you opt in.

## If something goes wrong

- *The provider call fails or hangs:* `.env` `LLM_PROVIDER=replay_demo` and
  `docker compose up -d`: the recorded run answers the four benchmark tasks (they replace the
  summary and calendar requests in steps 2 to 5; use the **New app** text; the other recorded requests are in `benchmarks/tasks.yaml`).
- *Docker is slow or a preview does not start:* the delivery page still has the report and zip; say
  so and move on. Previews take up to a minute to start the first time.
- *The board looks stuck:* the page updates by itself (server-sent events, falling back to
  polling). Reload once.
- *Nothing works at all:* show the recorded benchmark file on `/compare` and these steps with
  screenshots from `docs/demo/` if you have taken them; the numbers are in
  `data/benchmarks/*.json` and are reproducible with `python -m benchmarks.run`.

## Known limits

- Docker Desktop on Windows is the only tested setup. Not tested on Linux: there the broker
  container may be unable to reach a preview published on the Docker host's 127.0.0.1 through
  `host.docker.internal`, in which case the preview health check and smoke test fail and the
  delivery has no preview link. Running the broker with host networking is the likely fix.
- The first onboarding of a Python project downloads packages through the egress proxy (about a
  minute); later runs reuse the package cache volume.
- The numbers on `/compare` come from the mock provider: its token counts are the mock's own.

## Rehearsal log

The last full rehearsal is recorded at the bottom of `specs/08-runtime-demo/tasks.md`.
