"""Task Classifier: rules first; one cheap LLM call only when the rules disagree.

Each rule that fires votes for a task type. Confidence is the share of votes for the
winner. Below `classifier.min_confidence` one call returns only `task_type` and
`complexity`; if that answer cannot be parsed, the rules' choice stands (safe default).
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass

from factory.agents.base import BaseAgent
from factory.agents.context import as_data
from factory.agents.types import ClassifierInput, ClassifierLLMOutput
from factory.core.errors import ParseError
from factory.core.interfaces import AgentContext
from factory.core.policy import ComplexityThresholds, Policy
from factory.schemas.common import AgentName, Complexity, Route, TaskType
from factory.schemas.project import ProjectMode, SourceKind
from factory.schemas.specs import TaskProfile

log = logging.getLogger(__name__)

_I = re.IGNORECASE
ERROR_RE = re.compile(
    r"\b(?:errors?|bugs?|buggy|fix(?:es|ed)?|crash(?:es|ed|ing)?|fail(?:s|ed|ing|ure)?|"
    r"exceptions?|500|traceback|broken|not working|doesn'?t work|wrong|incorrect(?:ly)?|"
    r"regression)\b|\b[A-Z][A-Za-z]+(?:Error|Exception)\b", _I)
TRACEBACK_RE = re.compile(
    r"Traceback \(most recent call last\)|File \"[^\"]+\", line \d+|"
    r"\bat [\w.$<>]+ \(?[^\s()]+:\d+(?::\d+)?\)?")
REFACTOR_RE = re.compile(
    r"\b(?:refactor(?:s|ed|ing)?|clean(?:\s|-)?up|rename|restructur(?:e|ing)|"
    r"reorgani[sz]e|simplify|tidy(?:\s|-)?up|split .* into smaller)\b", _I)
FEATURE_RE = re.compile(
    r"\b(?:add(?:s|ing)?|implement(?:s|ing)?|support(?:s|ing)?|integrat(?:e|es|ion|ing)|"
    r"allow(?:s|ing)?|enable(?:s|ing)?|introduce|extend|create|build|make|provide|"
    r"let (?:users|people|managers|admins))\b", _I)
NEW_APP_RE = re.compile(
    r"\b(?:from scratch|new (?:app|application|project|service|website)|"
    r"(?:build|create|make|develop|write|start|set up|need)\b.{0,60}?\b"
    r"(?:app|application|api|website|site|tool|tracker|system|service|backend|portal|"
    r"platform|project))\b", _I | re.DOTALL)
INTEGRATION_RE = re.compile(
    r"\b(?:stripe|paypal|slack|e-?mail|smtp|sms|twilio|oauth|sso|google|github|s3|aws|"
    r"azure|webhooks?|kafka|rabbitmq|redis|elasticsearch|sendgrid|payments?|"
    r"third[- ]party|external api)\b", _I)
_DETERMINERS = {"a", "an", "the", "each", "every", "all", "their", "its", "our", "my",
                "your", "his", "her", "per", "of", "for", "with", "by", "new", "multiple",
                "and", "or", "many"}
_NOT_ENTITIES = {
    "small", "simple", "new", "big", "large", "single", "basic", "few", "some", "this",
    "that", "these", "those", "it", "them", "way", "time", "page", "list", "use", "can",
    "able", "is", "are", "was", "be", "when", "where", "which", "who", "what", "how",
    "need", "want", "should", "would", "will", "must", "also", "please", "thing", "things",
    "add", "adds", "delete", "complete", "update", "show", "see", "get", "set", "make",
    "allow", "let", "app", "application", "api", "system", "service", "user", "users"}
TYPE_PRIORITY = [TaskType.bug_fix, TaskType.refactor, TaskType.feature, TaskType.new_app]
ROUTE_FOR = {TaskType.new_app: Route.new_app, TaskType.feature: Route.feature,
             TaskType.refactor: Route.feature, TaskType.bug_fix: Route.bug_fix}


@dataclass
class RuleResult:
    votes: Counter
    reasons: list[str]
    analysis_only: bool

    @property
    def winner(self) -> TaskType | None:
        if not self.votes:
            return None
        top = max(self.votes.values())
        return next(t for t in TYPE_PRIORITY if self.votes.get(t) == top)

    @property
    def confidence(self) -> float:
        total = sum(self.votes.values())
        return round(self.votes[self.winner] / total, 2) if total else 0.0


def has_existing_code(data: ClassifierInput) -> bool:
    if data.source_kind == SourceKind.new:
        return False
    return data.profile is None or data.profile.file_count > 0


def apply_rules(data: ClassifierInput) -> RuleResult:
    text, code = data.request, has_existing_code(data)
    votes: Counter = Counter()
    reasons: list[str] = []

    def vote(task_type: TaskType, reason: str) -> None:
        votes[task_type] += 1
        reasons.append(reason)

    if data.source_kind == SourceKind.new:
        vote(TaskType.new_app, "source is a new project")
    if not code and NEW_APP_RE.search(text):
        vote(TaskType.new_app, "asks to build a new app")
    if code and ERROR_RE.search(text):
        vote(TaskType.bug_fix, "error words with existing code")
    if code and TRACEBACK_RE.search(text):
        vote(TaskType.bug_fix, "request holds a traceback")
    if REFACTOR_RE.search(text):
        vote(TaskType.refactor, "refactor words")
    if code and FEATURE_RE.search(text):
        vote(TaskType.feature, "add/implement words with existing code")
    analysis_only = data.profile is not None and data.profile.mode == ProjectMode.analysis_only
    if analysis_only:
        reasons.append("project is analysis-only (no enabled language profile)")
    return RuleResult(votes, reasons, analysis_only)


def _entities(text: str) -> set[str]:
    """Rough noun count: words after a determiner or plural words; adjacent ones form
    one entity ("approval rules" counts once, as "rule")."""
    found: list[str] = []
    for part in re.split(r"[,.;:!?()\n]", text):
        _phrase_entities(re.findall(r"[A-Za-z][A-Za-z-]+", part), found)
    return set(found)


def _phrase_entities(words: list[str], found: list[str]) -> None:
    previous_was_entity = False
    for prev, word in zip(["", *words], words, strict=False):
        low = word.lower()
        if len(low) < 3 or low in _NOT_ENTITIES or low in _DETERMINERS:
            previous_was_entity = False
            continue
        plural = low.endswith("s") and not low.endswith("ss") and len(low) > 3
        if prev.lower() in _DETERMINERS or plural or previous_was_entity:
            name = low[:-1] if plural else low
            if previous_was_entity and found:
                found[-1] = name
            else:
                found.append(name)
            previous_was_entity = True
        else:
            previous_was_entity = False


def _level(value: int, simple_max: int, medium_max: int) -> int:
    return 0 if value <= simple_max else 1 if value <= medium_max else 2


def complexity_of(data: ClassifierInput, limits: ComplexityThresholds
                  ) -> tuple[Complexity, str]:
    words = len(data.request.split())
    entities = len(_entities(data.request))
    integrations = len({m.group(0).lower() for m in INTEGRATION_RE.finditer(data.request)})
    levels = [_level(words, limits.simple_max_words, limits.medium_max_words),
              _level(entities, limits.simple_max_entities, limits.medium_max_entities),
              0 if integrations == 0 else 1 if integrations <= limits.medium_max_integrations
              else 2]
    level = max(levels)
    large = data.profile is not None and data.profile.file_count > limits.large_repo_files
    if large:
        level = min(level + 1, 2)
    names = [Complexity.simple, Complexity.medium, Complexity.complex]
    reason = (f"complexity {names[level].value}: {words} words, {entities} entities, "
              f"{integrations} integrations" + (", large repository" if large else ""))
    return names[level], reason


def build_profile(task_type: TaskType, complexity: Complexity, *, analysis_only: bool,
                  policy: Policy, classified_by: str, confidence: float,
                  reasons: list[str]) -> TaskProfile:
    route = Route.analysis_only if analysis_only else ROUTE_FOR[task_type]
    table = policy.routes[route]
    return TaskProfile(
        task_type=task_type, complexity=complexity, route=route,
        needs_requirements=route in (Route.new_app, Route.feature, Route.analysis_only),
        needs_architecture=route == Route.new_app or (
            route == Route.feature and complexity == Complexity.complex),
        agents=list(table.agents),
        parallel_groups=[[a.value for a in group] for group in table.parallel_groups],
        validation=list(table.validation), classified_by=classified_by,
        confidence=confidence, reasons=reasons)


class Classifier(BaseAgent):
    name = AgentName.classifier
    prompt_name = "classifier"
    limits_key = "classifier"

    async def run(self, data: ClassifierInput, ctx: AgentContext) -> TaskProfile:
        policy = ctx.policy
        rules = apply_rules(data)
        complexity, complexity_reason = complexity_of(data, policy.classifier.complexity)
        code = has_existing_code(data)
        fallback = rules.winner or (TaskType.feature if code else TaskType.new_app)
        reasons = [*rules.reasons, complexity_reason]
        confidence = rules.confidence
        if rules.analysis_only or confidence >= policy.classifier.min_confidence:
            return build_profile(fallback, complexity, analysis_only=rules.analysis_only,
                                 policy=policy, classified_by="rules",
                                 confidence=confidence if rules.votes else 1.0,
                                 reasons=reasons)
        try:
            answer = await self.call_structured(ctx, ClassifierLLMOutput, self._prompt(data))
        except ParseError:
            log.warning("classifier LLM answer unusable; rules kept",
                        extra={"fields": {"run_id": ctx.run_id}})
            return build_profile(fallback, complexity, analysis_only=False, policy=policy,
                                 classified_by="rules", confidence=confidence,
                                 reasons=[*reasons, "LLM answer unusable, rules kept"])
        task_type = answer.task_type
        if task_type == TaskType.new_app and code:
            task_type = TaskType.feature   # a new app cannot replace existing code
        return build_profile(task_type, answer.complexity, analysis_only=False, policy=policy,
                             classified_by="llm", confidence=confidence,
                             reasons=[*reasons, f"rules unsure ({confidence:.2f}); LLM chose "
                                      f"{task_type.value}"])

    @staticmethod
    def _prompt(data: ClassifierInput) -> str:
        if has_existing_code(data):
            profile = data.profile
            facts = (f"Existing project: {profile.language.value}, {profile.file_count} files"
                     if profile else "Existing project.")
        else:
            facts = "No existing code (new project)."
        return f"{facts}\n{as_data('request', data.request)}\nClassify the request."


__all__ = ["Classifier", "apply_rules", "build_profile", "complexity_of"]
