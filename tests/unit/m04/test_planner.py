"""T04-06: planner deterministic split and LLM edge fallback (AC-M04-05)."""

from __future__ import annotations

from factory.agents.planner import (
    Planner,
    deterministic_plan,
    has_cycle,
    resource_of,
    validate_plan,
)
from factory.agents.types import PlannerInput
from factory.onboarding.index import CodeRef
from factory.schemas.specs import ArchitectureSpec, Endpoint, ModuleSpec, TaskProfile
from tests.unit.m04.conftest import make_ctx, make_policy, write_fixture
from tests.unit.m04.samples import todo_architecture


def task_profile(route: str = "new_app", complexity: str = "medium") -> TaskProfile:
    table = make_policy().routes[route]
    return TaskProfile(task_type="new_app" if route == "new_app" else "feature",
                       complexity=complexity, route=route, needs_requirements=True,
                       needs_architecture=True, agents=table.agents, parallel_groups=[],
                       validation=table.validation, classified_by="rules", confidence=1.0,
                       reasons=[])


def endpoint(method: str, path: str, criteria=()) -> Endpoint:
    return Endpoint(method=method, path=path, request_schema=None, response_schema=None,
                    status_codes=[200], criteria_ids=list(criteria))


def graph(plan) -> dict[str, list[str]]:
    return {t.id: t.depends_on for t in plan.tasks}


async def test_ac_m04_05_new_app_split():
    ctx, spy = make_ctx()
    plan = await Planner().run(PlannerInput(task=task_profile(), architecture=todo_architecture()),
                               ctx)
    assert spy.calls == 0
    t1, t2, t3 = plan.tasks
    assert (t1.id, t1.kind, t1.files) == ("T1", "migration", ["app/db.py", "app/models.py"])
    assert t1.interfaces == ["table todos"] and t1.depends_on == []
    assert (t2.kind, t2.files, t2.depends_on) == (
        "backend", ["app/routers/todos.py", "app/main.py"], ["T1"])
    assert t2.interfaces == ["GET /todos", "POST /todos", "GET /todos/{todo_id}",
                             "DELETE /todos/{todo_id}"]
    assert t2.criteria_ids == ["AC-2", "AC-1", "AC-3"]
    assert (t3.kind, t3.files, t3.depends_on) == ("frontend", ["static/index.html"], [])
    assert t3.interfaces == t2.interfaces


def test_ac_m04_05_same_input_same_plan():
    data = PlannerInput(task=task_profile(), architecture=todo_architecture())
    assert deterministic_plan(data) == deterministic_plan(data.model_copy(deep=True))


def test_new_app_without_ui_module_gets_a_page_and_loose_routers():
    arch = ArchitectureSpec(stack="FastAPI", modules=[], tables=[],
                            endpoints=[endpoint("GET", "/api/v1/books/{id}", ["AC-1"]),
                                       endpoint("GET", "/authors")],
                            file_layout=[], security_notes=[])
    plan = deterministic_plan(PlannerInput(task=task_profile(), architecture=arch))
    assert [(t.title, t.files, t.depends_on) for t in plan.tasks] == [
        ("Endpoints /books", ["app/routers/books.py"], []),
        ("Endpoints /authors", ["app/routers/authors.py"], []),
        ("Web page", ["static/index.html"], []),
    ]
    validate_plan(plan)


def test_feature_split_one_task_per_changed_module_migrations_first():
    from factory.schemas.project import Column, Table

    arch = ArchitectureSpec(
        stack="FastAPI",
        modules=[ModuleSpec(name="leaves", files=["app/routers/leaves.py"], depends_on=[]),
                 ModuleSpec(name="migrations", files=["migrations/002_reason.sql"],
                            depends_on=[]),
                 ModuleSpec(name="reports", files=["app/reports.py"], depends_on=["leaves"])],
        tables=[Table(name="leaves", primary_key=["id"],
                      columns=[Column(name="id", type="INTEGER", nullable=False)])],
        endpoints=[endpoint("GET", "/api/leaves/export", ["AC-1"]),
                   endpoint("GET", "/stats", ["AC-2"])],
        file_layout=[], security_notes=[])
    plan = deterministic_plan(PlannerInput(task=task_profile("feature"), architecture=arch))
    assert [(t.id, t.kind, t.files) for t in plan.tasks] == [
        ("T1", "migration", ["migrations/002_reason.sql"]),
        ("T2", "backend", ["app/routers/leaves.py"]),
        ("T3", "backend", ["app/reports.py"]),
    ]
    assert graph(plan) == {"T1": [], "T2": ["T1"], "T3": ["T1", "T2"]}
    assert plan.tasks[1].interfaces == ["GET /api/leaves/export"]
    assert plan.tasks[2].interfaces == ["GET /stats"]   # no owner: last changed module


def test_bug_fix_is_one_fix_task_with_located_refs():
    refs = [CodeRef(path="app/services.py", symbol="calculate_balance", start=25, end=27),
            CodeRef(path="app/services.py", symbol="LeaveService.can_approve", start=21,
                    end=22)]
    plan = deterministic_plan(PlannerInput(task=task_profile("bug_fix"), bug_refs=refs,
                                           request="Balance is negative\nmore text"))
    (task,) = plan.tasks
    assert (task.id, task.kind, task.files) == ("T1", "fix", ["app/services.py"])
    assert task.interfaces == ["calculate_balance", "LeaveService.can_approve"]
    assert task.title == "Fix: Balance is negative"


def cyclic_arch(n: int) -> ArchitectureSpec:
    modules = [ModuleSpec(name="models", files=["app/models.py"], depends_on=[])]
    modules += [ModuleSpec(name=f"mod{i}", files=[f"app/mod{i}.py"],
                           depends_on=[f"mod{(i % n) + 1}"]) for i in range(1, n + 1)]
    return ArchitectureSpec(stack="FastAPI", modules=modules, tables=[], endpoints=[],
                            file_layout=[], security_notes=[])


async def test_module_cycle_broken_deterministically_when_not_complex():
    ctx, spy = make_ctx()
    plan = await Planner().run(PlannerInput(task=task_profile("feature"),
                                            architecture=cyclic_arch(3)), ctx)
    assert spy.calls == 0
    validate_plan(plan)
    assert not has_cycle(graph(plan))
    assert graph(plan) == {"T1": [], "T2": ["T1", "T3"], "T3": ["T1", "T4"], "T4": ["T1"]}


async def test_ac_m04_05_llm_edges_only_for_complex_large_graphs():
    ctx, spy = make_ctx()
    data = PlannerInput(task=task_profile("feature", "complex"), architecture=cyclic_arch(7))
    plan = await Planner().run(data, ctx)
    assert spy.calls == 1
    assert spy.requests[0].prompt_version.startswith("planner@1+_shared@")
    assert "<<<DATA:tasks>>>" in spy.prompt()
    validate_plan(plan)
    assert graph(plan)["T3"] == ["T1", "T2"] and graph(plan)["T2"] == ["T1"]
    assert graph(plan)["T8"] == ["T1", "T6"]


async def test_invalid_llm_edges_keep_the_deterministic_plan(mock_dir):
    write_fixture(mock_dir, "planner", "bad", '{"edges": [["T2", "T3"], ["T3", "T2"]]}')
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    data = PlannerInput(task=task_profile("feature", "complex"), architecture=cyclic_arch(7))
    plan = await Planner().run(data, ctx)
    assert spy.calls == 1
    assert plan == deterministic_plan(data)


def test_validate_plan_rejects_unknown_and_cyclic():
    import pytest

    from factory.core.errors import ParseError
    from factory.schemas.plan import DevTask, ImplementationPlan

    def task(task_id, deps):
        return DevTask(id=task_id, title="t", kind="backend", files=[], interfaces=[],
                       depends_on=deps, criteria_ids=[], ticket_key=None)

    for tasks in ([task("T1", ["T9"])], [task("T1", ["T2"]), task("T2", ["T1"])],
                  [task("T1", []), task("T1", [])]):
        with pytest.raises(ParseError):
            validate_plan(ImplementationPlan(tasks=tasks))


def test_resource_of():
    assert resource_of("/api/v1/orders/{id}") == "orders"
    assert resource_of("/") == "root" and resource_of("/{id}") == "root"
