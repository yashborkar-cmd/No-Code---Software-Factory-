"""The task ledger: `LedgerState` per task ticket, persisted on the ticket.

pending -> ready (dependencies done) -> running (atomic claim) -> task_check ->
merge_queue -> done; failures go to retry_queued -> running; exhausted -> parked.
A parked task parks its dependents (marker `blocked`); independent tasks continue.
"""

from __future__ import annotations

from collections.abc import Iterable

from factory.core.errors import ContractError
from factory.orchestration.tickets import TicketService
from factory.schemas.plan import DevTask, ImplementationPlan
from factory.schemas.tickets import LedgerState, TicketMarker

L = LedgerState
MOVES: dict[LedgerState, frozenset[LedgerState]] = {
    L.pending: frozenset({L.ready, L.parked}),
    L.ready: frozenset({L.running, L.pending, L.parked}),
    # running/task_check -> done: a fix of already merged code was abandoned (code kept)
    L.running: frozenset({L.task_check, L.retry_queued, L.parked, L.done}),
    L.task_check: frozenset({L.merge_queue, L.retry_queued, L.parked, L.done}),
    L.retry_queued: frozenset({L.running, L.parked}),
    L.merge_queue: frozenset({L.done, L.retry_queued, L.parked}),
    L.done: frozenset({L.retry_queued, L.parked}),     # blamed after a later merge
    L.parked: frozenset(),
}
FINISHED = frozenset({L.done, L.parked})


def dependents(plan: ImplementationPlan, task_id: str) -> list[str]:
    """Every task that depends on `task_id`, directly or not, in plan order."""
    found: set[str] = set()
    frontier = {task_id}
    while frontier:
        nxt = {t.id for t in plan.tasks if set(t.depends_on) & frontier} - found
        found |= nxt
        frontier = nxt
    return [t.id for t in plan.tasks if t.id in found]


class Ledger:
    def __init__(self, tickets: TicketService) -> None:
        self.tickets = tickets

    def state(self, key: str) -> LedgerState | None:
        return self.tickets.get(key).ledger_state

    def move(self, key: str, to: LedgerState) -> None:
        to = LedgerState(to)
        current = self.state(key)
        if current == to:
            return
        if current is None or to not in MOVES[current]:
            raise ContractError(f"illegal ledger move {key}: {current} -> {to.value}")
        self.tickets.set_ledger(key, to)

    def claim(self, key: str) -> bool:
        """Atomic `ready|retry_queued -> running`; True for exactly one caller."""
        return self.tickets.claim(key)

    # ---- plan-level views ----------------------------------------------------------
    @staticmethod
    def _key(task: DevTask) -> str:
        if task.ticket_key is None:
            raise ContractError(f"task {task.id} has no ticket")
        return task.ticket_key

    def states(self, plan: ImplementationPlan) -> dict[str, LedgerState | None]:
        return {t.id: self.state(self._key(t)) for t in plan.tasks}

    def release_ready(self, plan: ImplementationPlan,
                      held: Iterable[str] = ()) -> list[str]:
        """Move pending tasks whose dependencies are all done to ready (tasks in `held`
        stay pending, for example while an alert is open). Returns the released ids."""
        states = self.states(plan)
        held = set(held)
        released = []
        for task in plan.tasks:
            if states[task.id] != L.pending or task.id in held:
                continue
            if all(states.get(dep) == L.done for dep in task.depends_on):
                self.move(self._key(task), L.ready)
                released.append(task.id)
        return released

    def with_state(self, plan: ImplementationPlan, *wanted: LedgerState) -> list[DevTask]:
        states = self.states(plan)
        return [t for t in plan.tasks if states[t.id] in wanted]

    def all_finished(self, plan: ImplementationPlan) -> bool:
        return all(s in FINISHED for s in self.states(plan).values())

    def park(self, plan: ImplementationPlan, task_id: str, reason: str) -> list[str]:
        """Park a task (marker `parked`) and its dependents (marker `blocked`).
        Returns every task id parked by this call."""
        by_id = {t.id: t for t in plan.tasks}
        parked = []
        for tid, marker in [(task_id, TicketMarker.parked),
                            *((d, TicketMarker.blocked) for d in dependents(plan, task_id))]:
            key = self._key(by_id[tid])
            if self.state(key) == L.parked:
                continue
            self.move(key, L.parked)
            self.tickets.mark(key, marker)
            self.tickets.comment(key, "orchestrator",
                                 reason if tid == task_id else f"blocked: {task_id} is parked")
            parked.append(tid)
        return parked


__all__ = ["FINISHED", "MOVES", "Ledger", "dependents"]
