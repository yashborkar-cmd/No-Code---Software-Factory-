"""Classify and specify: `classify`, `locate_context`, `analyst`, `architect`,
`spec_combined`, `plan`, `plan_only`. Each calls one agent and writes its tickets."""

from __future__ import annotations

from factory.agents.analyst import high_impact_questions
from factory.agents.types import (
    AnalystInput,
    ArchitectInput,
    ClassifierInput,
    CombinedSpecInput,
    PlannerInput,
)
from factory.onboarding.index import locate
from factory.orchestration.alerts import AlertService, affected_stories
from factory.orchestration.runtime import RunContext, node
from factory.schemas.common import AgentName, Route
from factory.schemas.plan import ImplementationPlan
from factory.schemas.project import SourceKind
from factory.schemas.specs import ArchitectureSpec, RequirementsSpec
from factory.schemas.tickets import TicketLink

LOCATE_LIMIT = 5


def _routes(rc: RunContext) -> list[str]:
    index = rc.base_index()
    return [f"{r.method} {r.path}" for r in index.routes] if index else []


def _existing_code(rc: RunContext) -> bool:
    return rc.state.get("source_kind") != SourceKind.new.value


def _story_tickets(rc: RunContext, spec: RequirementsSpec) -> dict[str, str]:
    keys = {}
    for i, story in enumerate(spec.stories):
        ticket = rc.deps.tickets.create_story(rc.project_id, rc.epic_key, story, spec.criteria,
                                              priority=i)
        keys[story.id] = ticket.key
    return keys


def _requirements_patch(rc: RunContext, spec: RequirementsSpec) -> dict:
    """Story tickets, then alert 7 for each blocking high-impact question."""
    keys = _story_tickets(rc, spec)
    alerts = []
    for question in high_impact_questions(spec):
        stories = affected_stories(question, spec)
        alert = AlertService(rc.deps).ambiguity(rc, question, [keys[s] for s in stories])
        alerts.append(alert.id)
    return {"requirements": spec, "alerts": alerts}


def _design_patch(rc: RunContext, arch: ArchitectureSpec) -> dict:
    rc.deps.tickets.create_designs(rc.project_id, rc.epic_key, arch)
    return {"architecture": arch}


class SpecNodes:
    deps: object

    @node
    async def classify(self, rc: RunContext) -> dict:
        data = ClassifierInput(request=rc.state["request"],
                               source_kind=rc.state.get("source_kind") or SourceKind.new,
                               profile=rc.profile if _existing_code(rc) else None)
        profile = await rc.call(lambda: rc.deps.agents.classifier.run(data, rc.agent_ctx()))
        skipped = ([a for a in AgentName if a not in profile.agents]
                   if rc.strategy.skip_by_route else [])
        rc.event("classified", route=profile.route.value, by=profile.classified_by,
                 reasons=profile.reasons)
        return {"task_profile": profile, "skipped_agents": skipped}

    @node
    async def locate_context(self, rc: RunContext) -> dict:
        """Bug fix: find the code the request is about (no LLM)."""
        index = rc.index(rc.ws.main, rc.profile.fingerprint)
        refs = locate(index, rc.state["request"], limit=LOCATE_LIMIT)
        return {"code_refs": refs}

    @node
    async def analyst(self, rc: RunContext) -> dict:
        tp = rc.task_profile
        existing = _existing_code(rc)
        database = rc.profile.database
        data = AnalystInput(request=rc.state["request"], complexity=tp.complexity,
                            outline=rc.profile.outline if existing else None,
                            database_digest=database.digest if database and existing else None,
                            routes=_routes(rc) if existing else [])
        spec = await rc.call(lambda: rc.deps.agents.analyst.run(data, rc.agent_ctx()))
        return _requirements_patch(rc, spec)

    @node
    async def architect(self, rc: RunContext) -> dict:
        new_app = rc.route == Route.new_app
        data = ArchitectInput(requirements=rc.requirements, new_app=new_app,
                              profile=None if new_app else rc.profile)
        arch = await rc.call(lambda: rc.deps.agents.architect.run(data, rc.agent_ctx()))
        return _design_patch(rc, arch)

    @node
    async def spec_combined(self, rc: RunContext) -> dict:
        """Feature route: one call returns requirements and architecture."""
        data = CombinedSpecInput(request=rc.state["request"],
                                 complexity=rc.task_profile.complexity, profile=rc.profile,
                                 routes=_routes(rc))
        spec = await rc.call(lambda: rc.deps.agents.spec_combined.run(data, rc.agent_ctx()))
        return {**_requirements_patch(rc, spec.requirements),
                **_design_patch(rc, spec.architecture)}

    @node
    async def plan(self, rc: RunContext) -> dict:
        """Task tickets with `blocks` links (deterministic; LLM only for complex graphs)."""
        data = PlannerInput(task=rc.task_profile, architecture=rc.architecture,
                            bug_refs=rc.state.get("code_refs") or [],
                            request=rc.state["request"])
        plan = await rc.call(lambda: rc.deps.agents.planner.run(data, rc.agent_ctx()))
        tasks = []
        for i, task in enumerate(plan.tasks):
            ticket = rc.deps.tickets.create_task(rc.project_id, rc.epic_key, task, priority=i)
            tasks.append(task.model_copy(update={"ticket_key": ticket.key}))
        keys = {t.id: t.ticket_key for t in tasks}
        for task in tasks:
            for dep in task.depends_on:
                rc.deps.tickets.link(TicketLink(from_key=keys[dep], to_key=task.ticket_key,
                                                kind="blocks"))
        rc.event("planned", tasks=[t.id for t in tasks])
        return {"plan": ImplementationPlan(tasks=tasks)}

    @node
    async def plan_only(self, rc: RunContext) -> dict:
        """Analysis only (no enabled language profile): spec and tickets, no code."""
        rc.event("analysis_only", stories=len(rc.requirements.stories)
                 if rc.requirements else 0)
        return {"plan": ImplementationPlan(tasks=[])}


__all__ = ["SpecNodes"]
