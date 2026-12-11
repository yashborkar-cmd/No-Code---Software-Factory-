"""Task Planner: a deterministic split of the architecture into dev tasks.

- New app / feature: a models-and-migrations task first (when there are tables), one
  backend task per module with its endpoints, a UI task that needs only the contract
  (no dependencies, so it runs in parallel). New apps always get a UI task.
- Bug fix: one `fix` task with the located code refs.
- The LLM is asked only for dependency edges, and only when the task is complex and the
  module graph has more than 6 modules or a cycle. Its edges are validated (known ids,
  acyclic); otherwise the deterministic edges stand.

QA's criteria-test task is created by the orchestrator, not here. Same input, same plan.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from factory.agents.base import BaseAgent
from factory.agents.context import as_data
from factory.agents.types import PlannerEdges, PlannerInput
from factory.core.errors import ParseError
from factory.core.interfaces import AgentContext
from factory.onboarding.index import tokens
from factory.schemas.common import AgentName, Complexity, Route
from factory.schemas.plan import DevTask, ImplementationPlan
from factory.schemas.specs import ArchitectureSpec, Endpoint, ModuleSpec

log = logging.getLogger(__name__)

LLM_MODULE_THRESHOLD = 6
_MODEL_NAMES = {"models", "model", "db", "database", "schema", "schemas", "migrations",
                "migration", "entities", "entity", "data", "persistence"}
_MODEL_FILE_RE = re.compile(r"(?:^|/)(?:migrations?|models?|db|database|schema|entities)"
                            r"(?:/|\.|_|$)", re.IGNORECASE)
_UI_NAMES = {"ui", "frontend", "web", "page", "pages", "static", "client"}
_UI_FILE_RE = re.compile(r"(?:^|/)static/|\.(?:html|css|jsx|tsx|vue|svelte)$", re.IGNORECASE)
_PREFIX_SEGMENTS = {"api", "v1", "v2", "v3", "rest"}
UI_FILE = "static/index.html"


def endpoint_key(endpoint: Endpoint) -> str:
    return f"{endpoint.method.upper()} {endpoint.path}"


def resource_of(path: str) -> str:
    """The first literal path segment after `api` / version prefixes."""
    for segment in path.strip("/").split("/"):
        if segment and not segment.startswith(("{", ":", "<")) and \
                segment.lower() not in _PREFIX_SEGMENTS:
            return segment.lower()
    return "root"


def _is_model_module(module: ModuleSpec) -> bool:
    return module.name.lower() in _MODEL_NAMES or (
        bool(module.files) and all(_MODEL_FILE_RE.search(f) for f in module.files))


def _is_ui_module(module: ModuleSpec) -> bool:
    return module.name.lower() in _UI_NAMES or (
        bool(module.files) and all(_UI_FILE_RE.search(f) for f in module.files))


def _owns(module: ModuleSpec, resource: str) -> bool:
    wanted = tokens(resource)
    if wanted & tokens(module.name):
        return True
    return any(wanted & tokens(f.rsplit("/", 1)[-1].rsplit(".", 1)[0]) for f in module.files)


# ---- graph helpers ------------------------------------------------------------------

def _reaches(graph: dict[str, list[str]], start: str, goal: str) -> bool:
    seen, stack = set(), [start]
    while stack:
        node = stack.pop()
        if node == goal:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(graph.get(node, []))
    return False


def has_cycle(graph: dict[str, list[str]]) -> bool:
    state: dict[str, int] = {}          # 1 = on the current path, 2 = done

    def visit(node: str) -> bool:
        if state.get(node) == 1:
            return True
        if state.get(node) == 2:
            return False
        state[node] = 1
        if any(visit(dep) for dep in graph.get(node, [])):
            return True
        state[node] = 2
        return False

    return any(visit(node) for node in graph)


def validate_plan(plan: ImplementationPlan) -> None:
    """Raise `ParseError` unless ids are unique, dependencies known and acyclic."""
    ids = [t.id for t in plan.tasks]
    if len(set(ids)) != len(ids):
        raise ParseError("duplicate task ids")
    known = set(ids)
    graph = {t.id: list(t.depends_on) for t in plan.tasks}
    for task in plan.tasks:
        unknown = set(task.depends_on) - known
        if unknown or task.id in task.depends_on:
            raise ParseError(f"task {task.id} has invalid dependencies")
    if has_cycle(graph):
        raise ParseError("task dependencies have a cycle")


# ---- the split ----------------------------------------------------------------------

@dataclass
class _Draft:
    title: str
    kind: str
    files: list[str]
    interfaces: list[str] = field(default_factory=list)
    criteria: list[str] = field(default_factory=list)
    module: str | None = None
    module_deps: list[str] = field(default_factory=list)
    after_models: bool = False


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _drafts(arch: ArchitectureSpec, route: Route) -> list[_Draft]:
    model_modules = [m for m in arch.modules if _is_model_module(m)]
    ui_modules = [m for m in arch.modules if _is_ui_module(m) and m not in model_modules]
    backend = [m for m in arch.modules if m not in model_modules and m not in ui_modules]
    drafts: list[_Draft] = []
    if model_modules or arch.tables:
        files = _unique([f for m in model_modules for f in m.files])
        if not files:
            files = (["app/db.py", "app/models.py"] if route == Route.new_app else
                     [f for f in arch.file_layout if _MODEL_FILE_RE.search(f)])
        drafts.append(_Draft(title="Models and migrations", kind="migration", files=files,
                             interfaces=[f"table {t.name}" for t in arch.tables],
                             module="__models__"))
    by_module: dict[str, list[Endpoint]] = {m.name: [] for m in backend}
    loose: dict[str, list[Endpoint]] = {}
    for endpoint in arch.endpoints:
        resource = resource_of(endpoint.path)
        owner = next((m for m in backend if _owns(m, resource)), None)
        if owner is not None:
            by_module[owner.name].append(endpoint)
        else:
            loose.setdefault(resource, []).append(endpoint)
    for module in backend:
        endpoints = by_module[module.name]
        drafts.append(_Draft(
            title=f"Module {module.name}", kind="backend", files=list(module.files),
            interfaces=[endpoint_key(e) for e in endpoints],
            criteria=_unique([c for e in endpoints for c in e.criteria_ids]),
            module=module.name, module_deps=list(module.depends_on), after_models=True))
    for resource, endpoints in loose.items():
        backends = [d for d in drafts if d.kind == "backend"]
        if route != Route.new_app and backends:
            target = backends[-1]
            target.interfaces += [endpoint_key(e) for e in endpoints]
            target.criteria = _unique(target.criteria + [c for e in endpoints
                                                         for c in e.criteria_ids])
            continue
        files = [f"app/routers/{resource}.py"] if route == Route.new_app else []
        drafts.append(_Draft(
            title=f"Endpoints /{resource}", kind="backend", files=files,
            interfaces=[endpoint_key(e) for e in endpoints],
            criteria=_unique([c for e in endpoints for c in e.criteria_ids]),
            after_models=True))
    contract = [endpoint_key(e) for e in arch.endpoints]
    for module in ui_modules:
        title = "Web page" if module.name.lower() in _UI_NAMES else f"Web page {module.name}"
        drafts.append(_Draft(title=title, kind="frontend",
                             files=list(module.files), interfaces=contract))
    if route == Route.new_app and not ui_modules:
        drafts.append(_Draft(title="Web page", kind="frontend", files=[UI_FILE],
                             interfaces=contract))
    return drafts


def _edges(drafts: list[_Draft], ids: list[str]) -> dict[str, list[str]]:
    """Models first; module dependencies mapped to tasks; an edge that would close a
    cycle is dropped (earlier modules win), so the result is always acyclic."""
    by_module = {d.module: ids[i] for i, d in enumerate(drafts) if d.module}
    models = by_module.get("__models__")
    graph: dict[str, list[str]] = {i: [] for i in ids}
    for i, draft in enumerate(drafts):
        task_id = ids[i]
        wanted = [models] if draft.after_models and models else []
        wanted += [by_module[m] for m in draft.module_deps
                   if m in by_module and by_module[m] != task_id]
        for dep in _unique([w for w in wanted if w]):
            if not _reaches(graph, dep, task_id):
                graph[task_id].append(dep)
    return graph


def _module_graph_has_cycle(arch: ArchitectureSpec) -> bool:
    names = {m.name for m in arch.modules}
    return has_cycle({m.name: [d for d in m.depends_on if d in names] for m in arch.modules})


def deterministic_plan(data: PlannerInput) -> ImplementationPlan:
    if data.task.route == Route.bug_fix or data.architecture is None:
        files = _unique([ref.path for ref in data.bug_refs])
        title = (data.request.strip().splitlines() or ["Fix"])[0][:60] or "Fix"
        return ImplementationPlan(tasks=[DevTask(
            id="T1", title=f"Fix: {title}", kind="fix", files=files,
            interfaces=_unique([ref.symbol for ref in data.bug_refs]), depends_on=[],
            criteria_ids=[], ticket_key=None)])
    drafts = _drafts(data.architecture, data.task.route)
    ids = [f"T{i + 1}" for i in range(len(drafts))]
    graph = _edges(drafts, ids)
    return ImplementationPlan(tasks=[
        DevTask(id=ids[i], title=d.title, kind=d.kind, files=d.files,
                interfaces=d.interfaces, depends_on=graph[ids[i]], criteria_ids=d.criteria,
                ticket_key=None)
        for i, d in enumerate(drafts)])


def needs_llm(data: PlannerInput) -> bool:
    arch = data.architecture
    return (arch is not None and data.task.route != Route.bug_fix
            and data.task.complexity == Complexity.complex
            and (len(arch.modules) > LLM_MODULE_THRESHOLD or _module_graph_has_cycle(arch)))


def apply_edges(plan: ImplementationPlan, edges: list[list[str]]) -> ImplementationPlan:
    """Replace backend-to-backend dependencies by the LLM's edges; models-first edges stay.
    Raises `ParseError` when the edges are invalid."""
    known = {t.id for t in plan.tasks}
    kinds = {t.id: t.kind for t in plan.tasks}
    models = {t.id for t in plan.tasks if t.kind == "migration"}
    graph = {t.id: [d for d in t.depends_on if d in models] for t in plan.tasks}
    for edge in edges:
        if len(edge) != 2 or edge[0] not in known or edge[1] not in known or edge[0] == edge[1]:
            raise ParseError(f"invalid edge {edge!r}")
        task, dep = edge
        if kinds[task] == "frontend":
            continue                     # the UI needs only the contract
        if dep not in graph[task]:
            graph[task].append(dep)
    updated = ImplementationPlan(tasks=[t.model_copy(update={"depends_on": graph[t.id]})
                                        for t in plan.tasks])
    validate_plan(updated)
    return updated


class Planner(BaseAgent):
    name = AgentName.planner
    prompt_name = "planner"
    limits_key = "planner"

    async def run(self, data: PlannerInput, ctx: AgentContext) -> ImplementationPlan:
        plan = deterministic_plan(data)
        validate_plan(plan)
        if not needs_llm(data):
            return plan
        try:
            answer = await self.call_structured(ctx, PlannerEdges, self._prompt(plan, data))
            return apply_edges(plan, answer.edges)
        except ParseError as exc:
            log.warning("planner LLM edges rejected; deterministic edges kept: %s", exc,
                        extra={"fields": {"run_id": ctx.run_id}})
            return plan

    @staticmethod
    def _prompt(plan: ImplementationPlan, data: PlannerInput) -> str:
        lines = [f"{t.id} [{t.kind}] {t.title}: files {', '.join(t.files) or '-'}; "
                 f"interfaces {', '.join(t.interfaces) or '-'}" for t in plan.tasks]
        modules = [f"{m.name} depends on {', '.join(m.depends_on) or 'nothing'}"
                   for m in (data.architecture.modules if data.architecture else [])]
        return (as_data("tasks", "\n".join(lines)) + "\n"
                + as_data("module_dependencies", "\n".join(modules))
                + "\nReturn the dependency edges between these task ids.")


__all__ = ["Planner", "apply_edges", "deterministic_plan", "has_cycle", "needs_llm",
           "resource_of", "validate_plan"]
