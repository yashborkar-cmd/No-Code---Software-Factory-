"""Conditional edges. Pure functions of the state: every edge goes to `deliver` once a
stop reason is set (budget, provider failure) so the run ends with a partial result."""

from __future__ import annotations

from langgraph.types import Send

from factory.orchestration.state import FactoryState, model
from factory.orchestration.strategies import config_for
from factory.schemas.common import Route
from factory.schemas.specs import TaskProfile

DELIVER = "deliver"


def stopped(state: FactoryState) -> bool:
    return bool(state.get("stop_reason"))


def _route(state: FactoryState) -> Route | None:
    profile = model(state, "task_profile", TaskProfile)
    return profile.route if profile else None


def _sequential(state: FactoryState) -> bool:
    return not config_for(state.get("strategy") or "parallel").skip_by_route


def then(target: str):
    """A plain edge that still honours the stop reason."""
    def edge(state: FactoryState) -> str:
        return DELIVER if stopped(state) else target
    edge.__name__ = f"then_{target}"
    return edge


def after_classify(state: FactoryState) -> str:
    if stopped(state):
        return DELIVER
    route = _route(state)
    if route == Route.bug_fix:
        return "locate_context"
    if route == Route.feature and not _sequential(state):
        return "spec_combined"
    return "analyst"            # new_app, analysis_only, feature under `sequential`


def after_locate(state: FactoryState) -> str:
    if stopped(state):
        return DELIVER
    return "analyst" if _sequential(state) else "plan"


def after_analyst(state: FactoryState) -> str:
    if stopped(state):
        return DELIVER
    return "plan_only" if _route(state) == Route.analysis_only else "architect"


def after_dispatch(state: FactoryState) -> list[Send] | str:
    if stopped(state):
        return DELIVER
    batch = state.get("batch") or []
    if batch:
        return [Send("qa_worker" if tid == "QA" else "task_worker", {**state, "task_id": tid})
                for tid in batch]
    if state.get("gate_alert"):
        return "alert_gate"
    return "integrate"


def by_hint(default: str):
    """Follow the `next` hint set by `integrate` or `review`."""
    def edge(state: FactoryState) -> str:
        return DELIVER if stopped(state) else (state.get("next") or default)
    edge.__name__ = f"by_hint_{default}"
    return edge


__all__ = ["DELIVER", "after_analyst", "after_classify", "after_dispatch", "after_locate",
           "by_hint", "stopped", "then"]
