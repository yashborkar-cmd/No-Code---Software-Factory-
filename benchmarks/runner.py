"""Run one benchmark cell: one task under one strategy, in a fresh workspace.

Fairness rules (every cell follows them): a new temporary data folder, database and
workspaces; the LLM cache switched off for every strategy; the same budget preset; the same
validation; the mock provider with a fixed seed. Token counts the provider reported are kept
apart from the ones the factory estimated, and an unknown cost stays `None`.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from benchmarks.tasks import ROOT, Task
from factory.core.policy import Policy, load_policy
from factory.core.settings import Settings, get_settings
from factory.orchestration.deps import Deps
from factory.orchestration.runner import Orchestrator, create_run
from factory.orchestration.strategies import NoCacheGateway
from factory.orchestration.workspaces import RunWorkspace
from factory.schemas.common import TokenSource, utcnow
from factory.schemas.project import Project, ProjectSource
from factory.storage.migrate import open_database

CONFIG_DIR = ROOT / "config"
MOCK_FIXTURES = ROOT / "fixtures" / "mock_llm"
ALLOWED_SOURCES = [ROOT / "fixtures" / "repos"]
DEMO_LATENCY_MS = (250, 900)


class Setup:
    """What a cell runs with: provider, sandbox kind, budget preset, latency, seed."""

    def __init__(self, provider: str = "mock", sandbox: str = "fake", preset: str = "balanced",
                 latency_ms: int | tuple[int, int] = 0, seed: int = 0,
                 record_to: Path | None = None, config_dir: Path | None = None) -> None:
        self.provider, self.sandbox, self.preset = provider, sandbox, preset
        self.latency_ms, self.seed = latency_ms, seed
        self.record_to = Path(record_to) if record_to else None    # keep each exchange here
        self.config_dir = Path(config_dir) if config_dir else CONFIG_DIR

    def replays(self) -> bool:
        """True when `provider` is a replay config (it answers from recordings only)."""
        if self.provider == "mock":
            return False
        from factory.llm.providers.registry import load_provider_config

        return load_provider_config(self.provider, self.config_dir).get("kind") == "replay"


def build_deps(root: Path, setup: Setup, policy: Policy | None = None) -> Deps:
    """Deps for one cell. The gateway never caches (`cache_policy="never"` on every call)."""
    from factory.llm import build_gateway
    from factory.orchestration.fakes import FakeSandbox

    root = Path(root)
    data_dir = root / "data"
    conn = open_database(data_dir / "factory.db")
    policy = policy or load_policy(setup.config_dir / "policy.yaml")
    if setup.record_to or setup.replays():           # record_replay is a feature flag
        policy = policy.model_copy(update={
            "features": policy.features.model_copy(update={"record_replay": True})})
    settings: Settings = get_settings().model_copy(update={
        "llm_provider": setup.provider, "factory_data_dir": data_dir,
        "factory_workspaces_dir": root / "workspaces",
        "factory_config_dir": setup.config_dir})
    provider = None
    if setup.provider == "mock":
        from factory.llm.providers.mock import MockConfig, MockProvider

        provider = MockProvider(MockConfig(fixtures_dir=str(MOCK_FIXTURES),
                                           latency_ms=setup.latency_ms, seed=setup.seed),
                                base_dir=ROOT)
    gateway = build_gateway(settings, policy, conn, provider=provider,
                            config_dir=setup.config_dir)
    if setup.sandbox == "docker":
        from factory.sandbox.local import LocalSandbox

        sandbox: Any = LocalSandbox(policy=policy, config_dir=setup.config_dir,
                                    workspaces_root=root / "workspaces")
    else:
        sandbox = FakeSandbox()
    return Deps(conn=conn, gateway=NoCacheGateway(gateway), sandbox=sandbox,
                policy_source=policy, workspaces_root=root / "workspaces", data_dir=data_dir,
                index_backend="fallback")


def create_task_run(deps: Deps, task: Task, strategy: str, preset: str):
    key = "BM"
    project = Project(id=f"p-{task.id}"[:40], key=key, name=task.title,
                      source=ProjectSource(kind=task.source.kind, url=None, branch=None,
                                           path=str(task.source_path) if task.source_path
                                           else None),
                      created_at=utcnow())
    deps.projects.create(project)
    if task.source.kind == "local":
        from factory.onboarding.service import onboard

        deps.onboard = lambda p: onboard(p, conn=deps.conn, sandbox=deps.sandbox,
                                         policy=deps.policy,
                                         workspaces_root=deps.workspaces_root,
                                         allowed_roots=ALLOWED_SOURCES)
    epic = deps.tickets.create_epic(project.id, task.request[:60], task.request)
    return create_run(deps, project.id, epic.key, strategy=strategy, preset=preset)


# ---- measuring ---------------------------------------------------------------------------

def token_figures(records: list) -> dict[str, dict[str, Any]]:
    """Measured (the provider reported them) and estimated (the factory counted) tokens,
    never added together. Cache hits add nothing. A record with no token count is counted
    in `unknown_calls`, and a cost that is unknown for any call makes the cost `None`."""
    billable = [r for r in records if not r.cache_hit]
    out: dict[str, dict[str, Any]] = {}
    for label, source in (("measured", TokenSource.provider), ("estimated", TokenSource.estimated)):
        rows = [r for r in billable if r.token_source == source]
        figures: dict[str, Any] = {
            "calls": len(rows),
            "tokens_in": sum(r.input_tokens or 0 for r in rows) if rows else None,
            "tokens_out": sum(r.output_tokens or 0 for r in rows) if rows else None,
            "unknown_calls": sum(1 for r in rows if r.input_tokens is None
                                 or r.output_tokens is None)}
        if label == "measured":
            costs = [r.cost_usd for r in rows]
            figures["cost_usd"] = (sum(costs) if rows and all(c is not None for c in costs)
                                   else None)
        out[label] = figures
    unknown = [r for r in billable if r.token_source not in (TokenSource.provider,
                                                             TokenSource.estimated)]
    out["unknown_calls"] = {"calls": len(unknown)}                    # type: ignore[assignment]
    return out


def check_expectations(task: Task, workspace: RunWorkspace, route: str | None) -> list[dict]:
    """The task's fixed validation: route, changed files and required text."""
    checks = [{"check": f"route is {task.expect.route}", "ok": route == task.expect.route}]
    changed = workspace.changed_files()
    for path in task.expect.changed:
        checks.append({"check": f"{path} changed", "ok": changed.get(path) is not None})
    for path, needles in task.expect.contains.items():
        text = changed.get(path) or ""
        for needle in needles:
            checks.append({"check": f"{path} contains {needle!r}", "ok": needle in text})
    return checks


def run_validation_tests(task: Task, deps: Deps, workspace: RunWorkspace, run_id: str,
                         project_id: str) -> dict[str, Any]:
    """The task's own tests, copied into the finished project and run by the sandbox. Only a
    real sandbox can run them; with the fake one they are reported as skipped."""
    if not task.validation_tests:
        return {"status": "none"}
    if not hasattr(deps.sandbox, "docker_available"):
        return {"status": "skipped", "reason": "fake sandbox runs no tests"}
    profile = deps.projects.get_profile(project_id)
    target = workspace.main / "tests"
    target.mkdir(parents=True, exist_ok=True)
    for path in (ROOT / task.validation_tests).glob("test_*.py"):
        shutil.copyfile(path, target / path.name)
    report = deps.sandbox.run_checks(workspace.main, profile, ["acceptance"], run_id=run_id)
    return {"status": "pass" if report.failed == 0 and report.errors == 0 and report.passed
            else "fail", "passed": report.passed, "failed": report.failed,
            "isolation": report.isolation}


def save_recordings(source: Path, target: Path) -> int:
    """Copy the recorded exchanges (`<provider>/<hash>.json`) to `target`; returns how many."""
    count = 0
    for path in sorted(Path(source).glob("*/*.json")):
        destination = target / path.parent.name / path.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
        count += 1
    return count


async def run_cell(task: Task, strategy: str, setup: Setup, *, keep: bool = False) -> dict:
    """Run `task` under `strategy` and return one result row."""
    from factory.delivery.collect import metrics

    root = Path(tempfile.mkdtemp(prefix=f"bench-{task.id}-{strategy}-"))
    deps = build_deps(root, setup)
    try:
        run = create_task_run(deps, task, strategy, setup.preset)
        started = time.monotonic()
        async with Orchestrator(deps) as orch:
            outcome = await orch.start(run.id)
        wall = time.monotonic() - started
        state = outcome.values
        records = deps.usage.for_run(run.id)
        m = metrics(run.id, state, deps, None)
        delivery = deps.deliveries.get(run.id)
        workspace = RunWorkspace(deps.workspaces_root, run.project_id, run.id)
        profile = state.get("task_profile")
        route = getattr(getattr(profile, "route", None), "value", getattr(profile, "route", None))
        checks = check_expectations(task, workspace, route)
        figures = token_figures(records)
        status = outcome.status.value
        validated = status == "done" and all(c["ok"] for c in checks)
        return {
            "task": task.id, "strategy": strategy, "status": status, "validated": validated,
            "calls": m.calls, "cache_hits": m.cache_hits, "errors": m.errors,
            "retries": m.retries, "wall_time_s": round(wall, 3),
            "pass_rate": delivery.pass_rate if delivery else None,
            "agents_run": m.agents_run, "agents_skipped": m.agents_skipped,
            "measured": figures["measured"], "estimated": figures["estimated"],
            "tokens_unknown_calls": figures["unknown_calls"]["calls"],
            "checks": checks,
            "sandbox_tests": run_validation_tests(task, deps, workspace, run.id, run.project_id),
        }
    finally:
        deps.conn.close()
        if setup.record_to:
            save_recordings(root / "data" / "recordings", setup.record_to)
        if not keep:
            shutil.rmtree(root, ignore_errors=True)
