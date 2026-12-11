"""The LangGraph workflow (`build_graph`).

```
intake -> onboard_check -> classify -+- bug_fix  -> locate_context ------------+
                                     +- feature  -> spec_combined -------------+
                                     +- new_app  -> analyst -> architect ------+-> plan
                                     +- analysis_only -> analyst -> plan_only -> deliver
plan -> dispatch (Send per ready task + one QA criteria-test task) -> task_worker* -> collect
collect -> merge_queue -> dispatch (more ready tasks) | alert_gate (alert 7) | integrate
integrate -> review | fix ; review -> preview | fix ; fix -> dispatch ; preview -> deliver
deliver -> END
```

Every edge goes to `deliver` once a stop reason is set. The checkpointer is LangGraph's
SQLite saver at `data/checkpoints.db`; the thread id is the run id.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from factory.orchestration import routing as r
from factory.orchestration.deps import Deps
from factory.orchestration.nodes import Nodes
from factory.orchestration.state import FactoryState

NODES = ["intake", "onboard_check", "classify", "locate_context", "analyst", "architect",
         "spec_combined", "plan", "plan_only", "dispatch", "task_worker", "qa_worker",
         "collect", "merge_queue", "alert_gate", "integrate", "fix", "review", "preview",
         "deliver"]


def build_graph(deps: Deps) -> StateGraph:
    """The workflow graph (not compiled). The strategy is per run (`state["strategy"]`):
    the same graph serves `sequential`, `adaptive` and `parallel`."""
    nodes = Nodes(deps)
    g = StateGraph(FactoryState)
    for name in NODES:
        g.add_node(name, getattr(nodes, name))
    deliver = r.DELIVER

    def plain(source: str, target: str) -> None:
        g.add_conditional_edges(source, r.then(target), [target, deliver])

    g.add_edge(START, "intake")
    plain("intake", "onboard_check")
    plain("onboard_check", "classify")
    g.add_conditional_edges("classify", r.after_classify,
                            ["locate_context", "spec_combined", "analyst", deliver])
    g.add_conditional_edges("locate_context", r.after_locate, ["analyst", "plan", deliver])
    g.add_conditional_edges("analyst", r.after_analyst, ["architect", "plan_only", deliver])
    plain("architect", "plan")
    plain("spec_combined", "plan")
    plain("plan", "dispatch")
    g.add_edge("plan_only", deliver)
    g.add_conditional_edges("dispatch", r.after_dispatch,
                            ["task_worker", "qa_worker", "alert_gate", "integrate", deliver])
    g.add_edge("task_worker", "collect")
    g.add_edge("qa_worker", "collect")
    plain("collect", "merge_queue")
    plain("merge_queue", "dispatch")
    plain("alert_gate", "dispatch")
    g.add_conditional_edges("integrate", r.by_hint("review"), ["review", "fix", deliver])
    plain("fix", "dispatch")
    g.add_conditional_edges("review", r.by_hint("preview"), ["preview", "fix", deliver])
    g.add_edge("preview", deliver)
    g.add_edge(deliver, END)
    return g


__all__ = ["NODES", "build_graph"]
