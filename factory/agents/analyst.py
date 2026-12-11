"""Business Analyst: request -> `RequirementsSpec` in one call.

After parsing, code (not the LLM) enforces the rules:
- a question stays blocking with impact "high" only for the alert-7 categories
  (contradictions, personal data, payments, access control); any other blocking question
  is downgraded and its default answer recorded as an assumption;
- at most N stories and M criteria for the complexity; story/criterion links are made
  consistent (unknown ids dropped).
"""

from __future__ import annotations

import re

from factory.agents.base import BaseAgent
from factory.agents.context import as_data
from factory.agents.types import AnalystInput
from factory.core.interfaces import AgentContext
from factory.schemas.common import AgentName, Complexity
from factory.schemas.specs import ClarifyingQuestion, RequirementsSpec

# (stories, criteria) per complexity; the specification gives about 8 and 20 for medium.
LIMITS = {Complexity.simple: (4, 10), Complexity.medium: (8, 20),
          Complexity.complex: (12, 30)}
ALERT7_RE = re.compile(
    r"\b(?:contradict\w*|conflict\w*|inconsistent|mutually exclusive|"
    r"personal (?:data|information|details)|pii|gdpr|privacy|private|e-?mail address\w*|"
    r"phone numbers?|home address\w*|date of birth|birth ?dates?|social security|ssn|"
    r"national id|passports?|health|medical|salar(?:y|ies)|"
    r"payments?|pay|paid|billing|invoices?|refunds?|charges?|credit cards?|card numbers?|"
    r"prices?|pricing|currency|"
    r"access|permissions?|roles?|admins?|administrators?|authori[sz]\w*|authenticat\w*|"
    r"log ?in|sign ?in|who can|visible to|see (?:other|others'|each other))\b",
    re.IGNORECASE)


def is_alert7(text: str) -> bool:
    """True for contradictions and decisions about personal data, payments or access."""
    return ALERT7_RE.search(text) is not None


def _question(q: ClarifyingQuestion, assumptions: list[str]) -> ClarifyingQuestion:
    if q.blocking and q.impact == "high" and not is_alert7(q.text):
        assumptions.append(f"{q.default_answer} (assumed for: {q.text})")
        return q.model_copy(update={"blocking": False, "impact": "low"})
    if q.blocking and q.impact == "low":
        return q.model_copy(update={"blocking": False})
    return q


def normalise_requirements(spec: RequirementsSpec, max_stories: int,
                           max_criteria: int) -> RequirementsSpec:
    assumptions = list(spec.assumptions)
    questions = [_question(q, assumptions) for q in spec.questions]
    stories = spec.stories[:max_stories]
    story_ids = {s.id for s in stories}
    criteria = [c for c in spec.criteria if c.story_id is None or c.story_id in story_ids]
    criteria = criteria[:max_criteria]
    criterion_ids = {c.id for c in criteria}
    stories = [s.model_copy(update={"criteria_ids": [c for c in s.criteria_ids
                                                     if c in criterion_ids]})
               for s in stories]
    linked = {c for s in stories for c in s.criteria_ids}
    stories_by_id = {s.id: s for s in stories}
    for c in criteria:               # a criterion names its story: list it there too
        if c.story_id in stories_by_id and c.id not in linked:
            stories_by_id[c.story_id].criteria_ids.append(c.id)
    return spec.model_copy(update={"stories": stories, "criteria": criteria,
                                   "assumptions": assumptions, "questions": questions})


def high_impact_questions(spec: RequirementsSpec) -> list[ClarifyingQuestion]:
    """The questions that become alert 7."""
    return [q for q in spec.questions if q.blocking and q.impact == "high"]


def analyst_prompt(data: AnalystInput) -> str:
    parts = [as_data("request", data.request)]
    if data.outline:
        parts.append(as_data("project_outline", data.outline))
    if data.database_digest:
        parts.append(as_data("database", data.database_digest))
    if data.routes:
        parts.append(as_data("existing_routes", "\n".join(data.routes)))
    parts.append("Write the requirements now.")
    return "\n".join(parts)


class Analyst(BaseAgent):
    name = AgentName.analyst
    prompt_name = "analyst"
    limits_key = "analyst"

    async def run(self, data: AnalystInput, ctx: AgentContext) -> RequirementsSpec:
        max_stories, max_criteria = LIMITS[data.complexity]
        spec = await self.call_structured(
            ctx, RequirementsSpec, analyst_prompt(data),
            values={"max_stories": str(max_stories), "max_criteria": str(max_criteria)})
        return normalise_requirements(spec, max_stories, max_criteria)


__all__ = ["LIMITS", "Analyst", "high_impact_questions", "is_alert7",
           "normalise_requirements"]
