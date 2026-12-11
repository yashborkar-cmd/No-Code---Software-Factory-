"""Combined analyst + architect for the `feature` route: one call returning
`{"requirements": ..., "architecture": ...}` with a reduced size (at most 4 stories,
only changed endpoints and tables). The same rules as the separate agents apply after
parsing (alert-7 questions, caps, contract normalisation)."""

from __future__ import annotations

from factory.agents.analyst import normalise_requirements
from factory.agents.architect import normalise_architecture, project_context
from factory.agents.base import BaseAgent
from factory.agents.context import as_data
from factory.agents.types import CombinedSpec, CombinedSpecInput
from factory.core.interfaces import AgentContext
from factory.schemas.common import AgentName

MAX_STORIES = 4
MAX_CRITERIA = 12


class CombinedSpecAgent(BaseAgent):
    # The combined call stands in for the analyst; its own prompt and policy limits.
    name = AgentName.analyst
    prompt_name = "spec_combined"
    limits_key = "spec_combined"

    async def run(self, data: CombinedSpecInput, ctx: AgentContext) -> CombinedSpec:
        profile = data.profile or ctx.profile
        parts = [as_data("request", data.request), *project_context(profile)]
        if data.routes:
            parts.append(as_data("existing_routes", "\n".join(data.routes)))
        parts.append("Write the combined spec now.")
        spec = await self.call_structured(ctx, CombinedSpec, "\n".join(parts))
        requirements = normalise_requirements(spec.requirements, MAX_STORIES, MAX_CRITERIA)
        return CombinedSpec(requirements=requirements, architecture=normalise_architecture(
            spec.architecture, requirements, new_app=False))


__all__ = ["CombinedSpecAgent"]
