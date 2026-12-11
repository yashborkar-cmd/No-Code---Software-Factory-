"""Sample specs shared by M04 tests: a small to-do app."""

from __future__ import annotations

from factory.schemas.project import Column, Table
from factory.schemas.specs import (
    AcceptanceCriterion,
    ArchitectureSpec,
    Endpoint,
    ModuleSpec,
    Requirement,
    RequirementsSpec,
    UserStory,
)


def todo_requirements() -> RequirementsSpec:
    return RequirementsSpec(
        problem="Keep a list of to-dos.",
        functional=[Requirement(id="FR-1", text="Create and list to-dos"),
                    Requirement(id="FR-2", text="Delete a to-do")],
        non_functional=[Requirement(id="NFR-1", text="Responses under 500 ms")],
        stories=[UserStory(id="US-1", as_a="user", i_want="to add to-dos",
                           so_that="I remember tasks", criteria_ids=["AC-1", "AC-2"]),
                 UserStory(id="US-2", as_a="user", i_want="to delete to-dos",
                           so_that="the list stays short", criteria_ids=["AC-3"])],
        criteria=[AcceptanceCriterion(id="AC-1", story_id="US-1", given="no to-dos",
                                      when="I POST /todos with a title",
                                      then="I get 201 and the to-do"),
                  AcceptanceCriterion(id="AC-2", story_id="US-1", given="two to-dos",
                                      when="I GET /todos", then="I get both"),
                  AcceptanceCriterion(id="AC-3", story_id="US-2", given="a to-do",
                                      when="I DELETE /todos/{id}", then="I get 204")],
        assumptions=["No login is needed."], questions=[])


def todo_architecture() -> ArchitectureSpec:
    body = {"type": "object", "properties": {"title": {"type": "string"}},
            "required": ["title"]}
    return ArchitectureSpec(
        stack="FastAPI + SQLite + pytest",
        modules=[ModuleSpec(name="models", files=["app/db.py", "app/models.py"], depends_on=[]),
                 ModuleSpec(name="todos", files=["app/routers/todos.py", "app/main.py"],
                            depends_on=["models"]),
                 ModuleSpec(name="ui", files=["static/index.html"], depends_on=["todos"])],
        tables=[Table(name="todos", primary_key=["id"],
                      columns=[Column(name="id", type="INTEGER", nullable=False),
                               Column(name="title", type="TEXT", nullable=False),
                               Column(name="done", type="INTEGER", nullable=False)])],
        endpoints=[
            Endpoint(method="GET", path="/todos", request_schema=None,
                     response_schema={"type": "array"}, status_codes=[200],
                     criteria_ids=["AC-2"]),
            Endpoint(method="POST", path="/todos", request_schema=body,
                     response_schema={"type": "object"}, status_codes=[201, 422],
                     criteria_ids=["AC-1"]),
            Endpoint(method="GET", path="/todos/{todo_id}", request_schema=None,
                     response_schema={"type": "object"}, status_codes=[200, 404],
                     criteria_ids=[]),
            Endpoint(method="DELETE", path="/todos/{todo_id}", request_schema=None,
                     response_schema=None, status_codes=[204, 404], criteria_ids=["AC-3"]),
        ],
        file_layout=["app/main.py", "app/db.py", "app/models.py", "app/routers/todos.py",
                     "static/index.html", "tests/test_todos.py"],
        security_notes=[])
