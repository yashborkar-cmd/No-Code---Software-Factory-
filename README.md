# AI Software Factory

Type what you want in plain language; the factory turns it into tested, working code. Agents work
tickets on a Jira-style board per project: they analyse the request, design it, plan tasks, write
code and tests in parallel, run everything in a sandbox, fix what fails, and deliver a report, a
zip and a live local preview. One human step (the request). Humans are alerted only when the
model provider fails, when a request is high-impact and ambiguous, or when the pass rate is low
at delivery. Nothing is ever deployed to production, merged or pushed unless you opt in.

It works with any LLM API through configuration only: `config/providers/*.yaml` describes the
endpoint, `config/models.yaml` the model names and prices. A deterministic mock provider runs
everything offline.

## Quick start

You need Python 3.11+, Git and Docker (Docker Desktop on Windows and macOS).

```powershell
scripts\setup.ps1            # Windows. Linux and macOS: sh scripts/setup.sh
docker compose up --build
```

Open http://127.0.0.1:8000 and add a project. `scripts/setup.ps1 -Check` (or
`sh scripts/setup.sh --check`) only reports which prerequisites are missing.

The setup script creates `.env` from `.env.example` (provider `mock`, no key needed), installs the
package, pulls the sandbox images, builds the factory image, creates the database and runs the
tests. Compose starts five services: `web` (the board, port 8000 on 127.0.0.1 only), `worker`,
`broker` (the only service with the Docker socket; it starts every sandbox container),
`reaper` (cleans up leftovers through the broker) and `egress-proxy` (the only way dependency
installs reach the internet, allowlisted to the package registries).

Local-folder projects are read from `/app/fixtures/repos` inside the containers (set
`FACTORY_ALLOWED_ROOTS` in `.env` to allow others; they are copied, the original is never
modified). Docker Desktop on Windows is the tested setup; see "Known limits" in `docs/demo.md`
for Linux.

## Try it

- **Demo:** `docs/demo.md`, a five-minute script (new project, feature with a fix loop, a parked
  task and its alert, delivery with a live preview, strategy comparison).
- **Competition day:** `docs/competition-day.md`, how to point the factory at the organisers' API
  without code changes, and the way back.
- **Compare strategies:** `python -m benchmarks.run` runs four tasks under three strategies with
  the cache off and writes `data/benchmarks/<time>.json` for the `/compare` page.

## Development

```powershell
python -m venv .venv
.venv\Scripts\activate                  # source .venv/bin/activate on Linux
pip install -e ".[dev]"
pytest                                  # all tests (Docker-marked ones skip without Docker)
pytest -m "not docker"                  # without Docker
ruff check factory tests benchmarks scripts
python -m factory.storage.migrate       # create or upgrade data/factory.db
python scripts/seed_demo.py             # a demo project and board with fake data
python -m factory.web                   # the web app (also: python -m factory.orchestration.worker)
python scripts/probe_provider.py        # check the configured LLM API
python scripts/pull_images.py --list    # sandbox images of the enabled language profiles
python scripts/demo_flags.py on|off     # demo feature flags in config/policy.yaml
```

Every demo extra sits behind a flag in `config/policy.yaml` (`features:`); the core flow works
with all of them off.

## Where things are

| Read | What |
|---|---|
| [`CLAUDE.md`](CLAUDE.md) | rules for working on the code (spec-driven, golden rules) |
| [`docs/architecture.md`](docs/architecture.md) | the agreed design and every locked decision |
| [`specs/README.md`](specs/README.md) | the modules, their specifications, plans, tasks and status |
| [`docs/demo.md`](docs/demo.md), [`docs/competition-day.md`](docs/competition-day.md) | runbooks |
| `factory/` | the code: `core`, `schemas`, `storage`, `llm`, `sandbox`, `onboarding`, `agents`, `orchestration`, `web`, `delivery` |
| `benchmarks/`, `fixtures/` | benchmark tasks and runner; mock LLM answers, sample repositories, recordings |
