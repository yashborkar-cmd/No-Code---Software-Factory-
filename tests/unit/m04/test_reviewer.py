"""T04-11: reviewer deterministic checks; optional LLM review (AC-M04-10)."""

from __future__ import annotations

from factory.agents.reviewer import Reviewer, dependencies, route_key
from factory.agents.types import ReviewerInput
from factory.onboarding.index import CodeIndex, Route, Symbol
from factory.schemas.code import FileBlock
from factory.schemas.plan import DevTask
from factory.schemas.reports import ReviewIssue
from tests.unit.m04.conftest import make_ctx, write_fixture
from tests.unit.m04.samples import todo_architecture

ROUTER = "app/routers/todos.py"


def index(routes: list[tuple[str, str]], long_function: bool = False) -> CodeIndex:
    symbols = [Symbol(kind="function", name="list_todos", qualname="list_todos", path=ROUTER,
                      start=5, end=12, signature="def list_todos()")]
    if long_function:
        symbols.append(Symbol(kind="function", name="huge", qualname="huge", path=ROUTER,
                              start=20, end=140, signature="def huge()"))
    return CodeIndex(fingerprint="fp", backend="fallback", root="", files=[], symbols=symbols,
                     routes=[Route(method=m, path=p, file=ROUTER, line=5, handler=None)
                             for m, p in routes])


ALL_ROUTES = [("GET", "/todos"), ("POST", "/todos"), ("GET", "/todos/{todo_id}"),
              ("DELETE", "/todos/{todo_id}")]


def task() -> DevTask:
    return DevTask(id="T2", title="Module todos", kind="backend",
                   files=[ROUTER, "app/main.py"],
                   interfaces=["GET /todos", "POST /todos", "GET /todos/{todo_id}",
                               "DELETE /todos/{todo_id}"],
                   depends_on=[], criteria_ids=["AC-1"], ticket_key=None)


def review_input(**changes) -> ReviewerInput:
    data = {"changed_files": [FileBlock(path=ROUTER, content="router = 1\n")],
            "task": task(), "architecture": todo_architecture(), "index": index(ALL_ROUTES),
            "baseline_routes": ["GET /health"]}
    data.update(changes)
    return ReviewerInput(**data)


def categories(report) -> list[tuple[str, str]]:
    return [(i.severity, i.category) for i in report.issues]


async def test_clean_change_has_no_issues_and_no_llm_call():
    ctx, spy = make_ctx()
    report = await Reviewer().run(review_input(), ctx)
    assert report.issues == [] and spy.calls == 0


async def test_ac_m04_10_flags_safety_missing_endpoints_and_scope_without_llm():
    safety = ReviewIssue(severity="major", category="py_eval", file=ROUTER, line=3,
                         message="eval() on input", source="static")
    data = review_input(
        safety_issues=[safety],
        index=index([("GET", "/todos"), ("GET", "/todos/{id}"), ("GET", "/debug")]),
        changed_files=[FileBlock(path=ROUTER, content="x\n"),
                       FileBlock(path="app/db.py", content="y\n")],
        previous_contents={"app/db.py": "old\n"})
    ctx, spy = make_ctx()
    report = await Reviewer().run(data, ctx)
    assert spy.calls == 0
    assert categories(report) == [
        ("blocking", "py_eval"),
        ("blocking", "missing_endpoint"),
        ("blocking", "missing_endpoint"),
        ("major", "unexpected_endpoint"),
        ("major", "scope"),
    ]
    missing = [i.message for i in report.issues if i.category == "missing_endpoint"]
    assert missing == ["contract endpoint POST /todos is not implemented",
                       "contract endpoint DELETE /todos/{todo_id} is not implemented"]
    assert all(i.source == "static" for i in report.issues)


async def test_new_file_inside_the_layout_is_in_scope():
    data = review_input(changed_files=[FileBlock(path="app/routers/helpers.py", content="")])
    report = await Reviewer().run(data, make_ctx()[0])
    assert report.issues == []


async def test_dependency_additions_and_large_functions():
    data = review_input(
        changed_files=[FileBlock(path=ROUTER, content="x\n"),
                       FileBlock(path="requirements.txt",
                                 content="fastapi>=0.110\nrequests==2.0  # http\nuvicorn\n")],
        previous_contents={"requirements.txt": "fastapi>=0.110\nuvicorn\n"},
        task=task().model_copy(update={"files": [ROUTER, "requirements.txt"]}),
        index=index(ALL_ROUTES, long_function=True))
    report = await Reviewer().run(data, make_ctx()[0])
    assert categories(report) == [("major", "dependency"), ("minor", "size")]
    assert "'requests'" in report.issues[0].message
    allowed = data.model_copy(update={"allowed_dependencies": ["requests"]})
    assert categories(await Reviewer().run(allowed, make_ctx()[0])) == [("minor", "size")]


def test_dependency_parsers():
    assert dependencies("package.json", '{"dependencies": {"express": "4"}, '
                        '"devDependencies": {"Jest": "29"}}') == {"express", "jest"}
    pyproject = '[project]\ndependencies = ["httpx>=0.27", "Pydantic_Core"]\n'
    assert dependencies("pyproject.toml", pyproject) == {"httpx", "pydantic-core"}
    assert dependencies("requirements-dev.txt", "-r base.txt\npytest\n") == {"pytest"}
    assert dependencies("package.json", "{not json") == set()
    assert dependencies("pom.xml", "<x/>") == set()


def test_route_keys_normalise_parameters():
    assert route_key("get", "/todos/{todo_id}") == route_key("GET", "/todos/:id")
    assert route_key("GET", "todos/<int:id>/") == "GET /todos/{}"


async def test_llm_review_only_when_complex_allowed_and_budget_left(mock_dir):
    answer = ('```json\n{"issues": [{"severity": "major", "category": "validation", '
              '"file": "app/routers/todos.py", "line": 7, "message": "title may be empty"}]}\n```')
    write_fixture(mock_dir, "reviewer", "review", answer, match="Review the changed files.")
    for complexity, allowed, budget, calls in [("complex", True, True, 1),
                                               ("medium", True, True, 0),
                                               ("complex", False, True, 0),
                                               ("complex", True, False, 0)]:
        ctx, spy = make_ctx(fixtures_dir=mock_dir)
        data = review_input(complexity=complexity, llm_review_allowed=allowed,
                            budget_remaining=budget)
        report = await Reviewer().run(data, ctx)
        assert spy.calls == calls
        if calls:
            (issue,) = report.issues
            assert (issue.source, issue.category, issue.line) == ("llm", "validation", 7)
            req = spy.requests[0]
            assert req.prompt_version.startswith("reviewer@1+_shared@")
            assert f"<<<DATA:file:{ROUTER}>>>" in req.messages[1].content


async def test_unusable_llm_review_keeps_static_findings(mock_dir):
    write_fixture(mock_dir, "reviewer", "bad", "looks fine to me")
    ctx, spy = make_ctx(fixtures_dir=mock_dir)
    data = review_input(complexity="complex", llm_review_allowed=True,
                        index=index([("GET", "/todos")]))
    report = await Reviewer().run(data, ctx)
    assert spy.calls == 2      # the call and one repair
    assert {i.category for i in report.issues} == {"missing_endpoint"}
