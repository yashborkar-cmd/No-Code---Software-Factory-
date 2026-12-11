"""Graph nodes. Each node is a thin async method: one agent call or one service call,
returning a state patch. `Nodes(deps)` binds them to their dependencies."""

from __future__ import annotations

from factory.orchestration.deps import Deps
from factory.orchestration.nodes.build import BuildNodes
from factory.orchestration.nodes.deliver import DeliverNodes
from factory.orchestration.nodes.intake import IntakeNodes
from factory.orchestration.nodes.review import ReviewNodes
from factory.orchestration.nodes.spec import SpecNodes
from factory.orchestration.nodes.task import TaskNodes
from factory.orchestration.nodes.verify import VerifyNodes


class Nodes(IntakeNodes, SpecNodes, BuildNodes, TaskNodes, VerifyNodes, ReviewNodes,
            DeliverNodes):
    def __init__(self, deps: Deps) -> None:
        self.deps = deps


__all__ = ["Nodes"]
