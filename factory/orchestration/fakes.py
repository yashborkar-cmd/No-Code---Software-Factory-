"""Fakes for workflow tests and offline demos: a scriptable `FakeSandbox`, a request-
recording gateway wrapper and `mock_deps()`, which wires the real agents to the mock
provider (fixture-backed) through the real gateway.

Nothing here runs generated code: `FakeSandbox` reads test names from the workspace and
answers with scripted `TestReport`s.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from factory.agents.qa import extract_test_names
from factory.core.interfaces import PreviewHandle
from factory.core.policy import Policy, load_policy
from factory.orchestration.deps import Agents, Deps
from factory.sandbox.coverage import criteria_in
from factory.sandbox.fingerprint import fingerprint
from factory.schemas.common import utcnow
from factory.schemas.llm import LLMRequest, LLMResponse
from factory.schemas.project import ProjectProfile
from factory.schemas.reports import TestFailure, TestReport
from factory.schemas.specs import Endpoint

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
MOCK_FIXTURES = REPO_ROOT / "fixtures" / "mock_llm"
TEST_SUFFIXES = (".py", ".js", ".ts", ".java", ".cs")
SKIP_DIRS = {".venv", "node_modules", "__pycache__", ".git", ".factory"}


# ---- reports ------------------------------------------------------------------------

def find_test_names(workspace: Path) -> list[str]:
    """Test names found in the workspace's test files (`tests/` folders and `test_*`)."""
    names: list[str] = []
    for path in sorted(Path(workspace).rglob("*")):
        if not path.is_file() or path.suffix not in TEST_SUFFIXES:
            continue
        parts = set(path.relative_to(workspace).parts)
        if parts & SKIP_DIRS:
            continue
        if not ({"tests", "test", "__tests__"} & parts or path.name.startswith("test_")):
            continue
        relative = path.relative_to(workspace).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        names += [f"{relative}::{name}" for name in extract_test_names(text)]
    return names


def passing_report(workspace: Path, levels: list[str]) -> TestReport:
    names = find_test_names(workspace) if _runs_tests(levels) else []
    coverage = {c: "pass" for name in names for c in criteria_in(name)}
    return TestReport(passed=len(names), failed=0, errors=0, skipped=0, duration_s=0.01,
                      failures=[], level_reached=levels[-1] if levels else "compile",
                      criteria_coverage=coverage, isolation="docker", passed_ids=names)


def failure(test_id: str, message: str = "assertion failed", *, file: str | None = None,
            line: int | None = None, trace: str = "") -> TestFailure:
    return TestFailure(test_id=test_id, file=file, line=line, message=message,
                       trace_tail=trace, fingerprint=fingerprint(test_id, message))


def failing_report(workspace: Path, levels: list[str], *failures: TestFailure) -> TestReport:
    """Every test in the workspace passes except the given failures."""
    base = passing_report(workspace, levels)
    failed = {f.test_id for f in failures}
    passed = [n for n in base.passed_ids if n not in failed]
    coverage = dict(base.criteria_coverage)
    for f in failures:
        for c in criteria_in(f.test_id):
            coverage[c] = "fail"
    return base.model_copy(update={"passed": len(passed), "failed": len(failures),
                                   "failures": list(failures), "passed_ids": passed,
                                   "criteria_coverage": coverage})


def _runs_tests(levels: list[str]) -> bool:
    return any(str(lv) in ("contract", "acceptance") for lv in levels)


# ---- the fake sandbox -----------------------------------------------------------------

@dataclass
class CheckCall:
    workspace: Path
    levels: list[str]
    test_ids: list[str] | None
    started: float = 0.0
    finished: float = 0.0

    @property
    def kind(self) -> str:
        """`task` for a task workspace, `main` for the run's main workspace."""
        return "task" if "tasks" in self.workspace.parts else "main"

    def read(self, relative: str) -> str | None:
        path = self.workspace / relative
        return path.read_text(encoding="utf-8") if path.is_file() else None


Rule = Callable[[CheckCall], TestReport | None]


def fail_when(relative: str, contains: str, test_id: str, message: str = "assertion failed",
              *, kind: str | None = None) -> Rule:
    """A rule: fail `test_id` when `relative` exists and contains `contains`."""
    def rule(call: CheckCall) -> TestReport | None:
        if kind is not None and call.kind != kind:
            return None
        content = call.read(relative)
        if content is None or contains not in content:
            return None
        return failing_report(call.workspace, call.levels,
                              failure(test_id, message, file=relative))
    return rule


class FakeSandbox:
    """Implements `SandboxClient`. Rules are tried in order; the first report wins;
    otherwise every test found in the workspace passes. Tracks concurrency."""

    def __init__(self, rules: list[Rule] | None = None, *, delay_s: float = 0.0,
                 raise_on: Callable[[CheckCall], BaseException | None] | None = None) -> None:
        self.rules = list(rules or [])
        self.delay_s = delay_s
        self.raise_on = raise_on
        self.calls: list[CheckCall] = []
        self.previews: list[PreviewHandle] = []
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def run_checks(self, workspace: Path, profile: ProjectProfile, levels: list,
                   test_ids: list[str] | None = None) -> TestReport:
        call = CheckCall(Path(workspace), [str(lv) for lv in levels], test_ids,
                         started=time.monotonic())
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.calls.append(call)
        try:
            if self.delay_s:
                time.sleep(self.delay_s)
            if self.raise_on is not None:
                error = self.raise_on(call)
                if error is not None:
                    raise error
            for rule in self.rules:
                report = rule(call)
                if report is not None:
                    return report
            return passing_report(call.workspace, call.levels)
        finally:
            call.finished = time.monotonic()
            with self._lock:
                self.active -= 1

    def start_preview(self, workspace: Path, profile: ProjectProfile,
                      run_id: str) -> PreviewHandle:
        handle = PreviewHandle(id=f"preview-{len(self.previews) + 1}",
                               url="http://127.0.0.1:18080", container_id=None,
                               expires_at=utcnow() + timedelta(minutes=30))
        self.previews.append(handle)
        return handle

    def stop_preview(self, preview_id: str) -> None:
        self.previews = [p for p in self.previews if p.id != preview_id]

    def run_smoke(self, handle: PreviewHandle, endpoints: list[Endpoint]) -> TestReport:
        coverage = {c: "pass" for ep in endpoints for c in ep.criteria_ids}
        return TestReport(passed=len(endpoints), failed=0, errors=0, skipped=0,
                          duration_s=0.01, failures=[], level_reached="preview",
                          criteria_coverage=coverage, isolation="docker")


# ---- gateway spy ----------------------------------------------------------------------

@dataclass
class RecordingGateway:
    """Wraps a gateway and keeps every request (tests count LLM calls per agent)."""

    inner: object
    requests: list[LLMRequest] = field(default_factory=list)

    async def call(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        return await self.inner.call(request)   # type: ignore[attr-defined]

    @property
    def budget(self):
        return getattr(self.inner, "budget", None)

    def count(self, agent: str | None = None, prompt: str | None = None) -> int:
        return sum(1 for r in self.requests
                   if (agent is None or r.agent == agent)
                   and (prompt is None or r.prompt_version.startswith(prompt)))


# ---- wiring -------------------------------------------------------------------------

def mock_deps(root: Path, *, sandbox: FakeSandbox | None = None, policy: Policy | None = None,
              fixtures_dir: Path | None = None, faults: list[str] | None = None,
              conn=None, **overrides) -> Deps:
    """Deps for a workflow test: database and workspaces under `root`, the real gateway on
    the mock provider, a `FakeSandbox` unless one is given."""
    from factory.core.settings import get_settings
    from factory.llm import build_gateway
    from factory.llm.providers.mock import Faults, MockConfig, MockProvider
    from factory.storage.migrate import open_database

    root = Path(root)
    data_dir = root / "data"
    conn = conn or open_database(data_dir / "factory.db")
    policy = policy or load_policy(CONFIG_DIR / "policy.yaml")
    provider = MockProvider(MockConfig(fixtures_dir=str(fixtures_dir or MOCK_FIXTURES),
                                       faults=Faults(script=list(faults or []))),
                            base_dir=REPO_ROOT)
    gateway = build_gateway(get_settings(), policy, conn, provider=provider,
                            config_dir=CONFIG_DIR)
    values = {"conn": conn, "gateway": RecordingGateway(gateway),
              "sandbox": sandbox or FakeSandbox(), "policy_source": policy,
              "workspaces_root": root / "workspaces", "data_dir": data_dir,
              "agents": Agents(), "index_backend": "fallback"}
    values.update(overrides)
    return Deps(**values)


__all__ = [
    "CheckCall",
    "FakeSandbox",
    "RecordingGateway",
    "Rule",
    "fail_when",
    "failing_report",
    "failure",
    "find_test_names",
    "mock_deps",
    "passing_report",
]
