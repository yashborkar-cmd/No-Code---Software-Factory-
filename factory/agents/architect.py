"""Solution Architect: requirements -> `ArchitectureSpec` in one call.

After parsing, code enforces the rules: a new app uses the template stack and layout;
endpoints carry only known criterion ids; module dependencies name known modules.
Existing projects keep their framework and conventions (stated in the prompt; the
reviewer checks the result against the code index).
"""

from __future__ import annotations

from factory.agents.base import BaseAgent
from factory.agents.context import as_data, language_brief, spec_digest
from factory.agents.types import ArchitectInput
from factory.core.interfaces import AgentContext
from factory.schemas.common import AgentName
from factory.schemas.project import ProjectProfile
from factory.schemas.specs import ArchitectureSpec, RequirementsSpec

TEMPLATE_STACK = "FastAPI + SQLite + pytest"
TEMPLATE_LAYOUT = ["app/main.py", "app/db.py", "app/models.py", "app/routers/",
                   "static/index.html", "tests/"]


def normalise_architecture(arch: ArchitectureSpec, requirements: RequirementsSpec | None,
                           *, new_app: bool) -> ArchitectureSpec:
    known_criteria = {c.id for c in requirements.criteria} if requirements else None
    endpoints = []
    for endpoint in arch.endpoints:
        criteria = [c for c in endpoint.criteria_ids
                    if known_criteria is None or c in known_criteria]
        path = "/" + endpoint.path.strip().lstrip("/")
        endpoints.append(endpoint.model_copy(update={
            "method": endpoint.method.strip().upper(), "path": path,
            "criteria_ids": list(dict.fromkeys(criteria)),
            "status_codes": sorted(set(endpoint.status_codes)) or [200]}))
    names = {m.name for m in arch.modules}
    modules = [m.model_copy(update={"depends_on": [d for d in m.depends_on
                                                   if d in names and d != m.name]})
               for m in arch.modules]
    update = {"endpoints": endpoints, "modules": modules}
    if new_app:
        update["stack"] = TEMPLATE_STACK
        update["file_layout"] = list(dict.fromkeys([*TEMPLATE_LAYOUT, *arch.file_layout]))
    return arch.model_copy(update=update)


def project_context(profile: ProjectProfile | None) -> list[str]:
    parts = [language_brief(profile)]
    if profile is not None:
        parts.append(as_data("project_outline", profile.outline))
        if profile.database is not None:
            parts.append(as_data("database", profile.database.digest))
    return parts


class Architect(BaseAgent):
    name = AgentName.architect
    prompt_name = "architect"
    limits_key = "architect"

    async def run(self, data: ArchitectInput, ctx: AgentContext) -> ArchitectureSpec:
        profile = data.profile or ctx.profile
        parts = [as_data("requirements", spec_digest(data.requirements, None))]
        if data.new_app:
            layout = data.template_layout or TEMPLATE_LAYOUT
            parts.append(f"New app on the template. Layout: {', '.join(layout)}")
            parts.append(language_brief(None))
        else:
            parts += project_context(profile)
        parts.append("Design the architecture now.")
        arch = await self.call_structured(ctx, ArchitectureSpec, "\n".join(parts))
        return normalise_architecture(arch, data.requirements, new_app=data.new_app)


__all__ = ["TEMPLATE_LAYOUT", "TEMPLATE_STACK", "Architect", "normalise_architecture",
           "project_context"]
