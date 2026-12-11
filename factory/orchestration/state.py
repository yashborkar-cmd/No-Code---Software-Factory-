"""`FactoryState`: what the graph carries between nodes. Ids and small values only; large
artifacts (code, patch sets, failure context) live in the run workspace or the database.

Reducers: "replace" fields use `latest` (the newest non-None value wins), so tasks that
run in the same step may write them without a conflict; dicts merge; lists append.
"""

from __future__ import annotations

import importlib
from enum import Enum
from typing import Annotated, Any, TypedDict

from pydantic import BaseModel

from factory.onboarding.index import CodeRef
from factory.schemas.common import AgentName
from factory.schemas.plan import ImplementationPlan
from factory.schemas.reports import ReviewReport, TestReport
from factory.schemas.specs import ArchitectureSpec, RequirementsSpec, TaskProfile


def latest(old: Any, new: Any) -> Any:
    """Replace: the new value wins unless it is None."""
    return old if new is None else new


def merge_dicts(old: dict | None, new: dict | None) -> dict:
    return {**(old or {}), **(new or {})}


def append(old: list | None, new: list | None) -> list:
    return [*(old or []), *(new or [])]


def append_unique(old: list | None, new: list | None) -> list:
    out = list(old or [])
    for item in new or []:
        if item not in out:
            out.append(item)
    return out


class FactoryState(TypedDict, total=False):
    # identity (replace)
    run_id: Annotated[str, latest]
    project_id: Annotated[str, latest]
    epic_key: Annotated[str, latest]
    request: Annotated[str, latest]
    strategy: Annotated[str, latest]
    preset: Annotated[str, latest]
    source_kind: Annotated[str, latest]
    profile_ref: Annotated[str | None, latest]          # profile fingerprint
    # agent outputs (replace)
    task_profile: Annotated[TaskProfile | None, latest]
    requirements: Annotated[RequirementsSpec | None, latest]
    architecture: Annotated[ArchitectureSpec | None, latest]
    plan: Annotated[ImplementationPlan | None, latest]
    code_refs: Annotated[list[CodeRef] | None, latest]  # located context (bug fix)
    # build progress
    task_results: Annotated[dict[str, dict], merge_dicts]
    handoff_notes: Annotated[dict[str, str], merge_dicts]
    batch: Annotated[list[str] | None, latest]          # task ids sent in the last dispatch
    test_report: Annotated[TestReport | None, latest]
    review: Annotated[ReviewReport | None, latest]
    integration_rounds: Annotated[int | None, latest]
    next: Annotated[str | None, latest]                 # routing hint from integrate/review
    gate_alert: Annotated[str | None, latest]           # alert 7 to wait for ("" = none)
    gated: Annotated[list[str], append_unique]          # alert-7 answers already recorded
    # outcome
    alerts: Annotated[list[str], append]
    errors: Annotated[list[str], append]
    skipped_agents: Annotated[list[AgentName], append_unique]
    labels: Annotated[list[str], append_unique]         # delivery labels found on the way
    stop_reason: Annotated[str | None, latest]
    budget: Annotated[dict | None, latest]


# ---- checkpoint serialisation ------------------------------------------------------------

_TYPE_MODULES = ["factory.schemas.common", "factory.schemas.specs", "factory.schemas.plan",
                 "factory.schemas.reports", "factory.schemas.code", "factory.schemas.project",
                 "factory.schemas.security", "factory.onboarding.index",
                 "factory.agents.types"]


def allowed_types() -> list[tuple[str, str]]:
    """(module, class) of every model and enum the state may hold, for the checkpointer's
    deserialisation allowlist."""
    found: set[tuple[str, str]] = set()
    for name in _TYPE_MODULES:
        module = importlib.import_module(name)
        for value in vars(module).values():
            if (isinstance(value, type) and issubclass(value, BaseModel | Enum)
                    and value.__module__.startswith("factory.")):
                found.add((value.__module__, value.__name__))
    return sorted(found)


def serializer():
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    return JsonPlusSerializer(allowed_msgpack_modules=allowed_types())


def model(state: FactoryState, key: str, kind: type[BaseModel]):
    """A model field, accepting a dict too (state written by an older checkpoint)."""
    value = state.get(key)
    if value is None or isinstance(value, kind):
        return value
    return kind.model_validate(value)


__all__ = ["FactoryState", "allowed_types", "append", "append_unique", "latest",
           "merge_dicts", "model", "serializer"]
