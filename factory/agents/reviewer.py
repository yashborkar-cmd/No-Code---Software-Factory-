"""Code Reviewer: static checks first; an LLM review only when the task is complex, the
preset allows `llm_review` and budget remains. The LLM returns issues, never code.

Static checks (no LLM): safety scan issues from M02 (blocking), architecture compliance
against the M03 index of the task workspace (every contract endpoint exists, no
unexpected new endpoints), files outside the task's scope, dependency additions not in
the plan, very large functions.
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
import tomllib
from typing import Literal

from factory.agents.base import BaseAgent
from factory.agents.context import as_data, spec_digest
from factory.agents.types import ReviewerInput
from factory.core.errors import ParseError
from factory.core.interfaces import AgentContext
from factory.schemas.common import AgentName, Complexity, StrictModel
from factory.schemas.reports import ReviewIssue, ReviewReport

log = logging.getLogger(__name__)

LLM_FILE_CHARS = 4000
LLM_TOTAL_CHARS = 12000
_PARAM_RE = re.compile(r"\{[^}]*\}|<[^>]*>|:[A-Za-z_]\w*")


class _LLMIssue(StrictModel):
    severity: Literal["blocking", "major", "minor"]
    category: str
    file: str
    line: int | None = None
    message: str


class _LLMReview(StrictModel):
    issues: list[_LLMIssue]


def route_key(method: str, path: str) -> str:
    path = "/" + path.strip("/")
    return f"{method.upper()} {_PARAM_RE.sub('{}', path)}"


def _issue(severity: str, category: str, file: str, message: str,
           line: int | None = None) -> ReviewIssue:
    return ReviewIssue(severity=severity, category=category, file=file, line=line,
                       message=message, source="static")


# ---- dependencies -------------------------------------------------------------------

def _requirement_name(spec: str) -> str | None:
    spec = spec.split("#", 1)[0].strip()
    if not spec or spec.startswith(("-", "git+", "http://", "https://")):
        return None
    name = re.split(r"[<>=!~\[;@ ]", spec, maxsplit=1)[0].strip()
    return name.lower().replace("_", "-") or None


def dependencies(path: str, content: str | None) -> set[str]:
    """Declared dependency names of a manifest; empty for unknown files."""
    if not content:
        return set()
    name = posixpath.basename(path).lower()
    try:
        if name.startswith("requirements") and name.endswith(".txt"):
            return {n for line in content.splitlines() if (n := _requirement_name(line))}
        if name == "package.json":
            data = json.loads(content)
            return {k.lower() for key in ("dependencies", "devDependencies",
                                          "peerDependencies") for k in data.get(key) or {}}
        if name == "pyproject.toml":
            project = tomllib.loads(content).get("project", {})
            specs = list(project.get("dependencies", []))
            for extra in (project.get("optional-dependencies") or {}).values():
                specs += extra
            return {n for s in specs if (n := _requirement_name(s))}
    except (ValueError, tomllib.TOMLDecodeError, AttributeError):
        return set()
    return set()


# ---- static checks ------------------------------------------------------------------

def _safety(data: ReviewerInput) -> list[ReviewIssue]:
    return [issue.model_copy(update={"severity": "blocking", "source": "static"})
            for issue in data.safety_issues]


def _architecture(data: ReviewerInput) -> list[ReviewIssue]:
    if data.index is None or data.architecture is None:
        return []
    issues: list[ReviewIssue] = []
    present = {route_key(r.method, r.path): r for r in data.index.routes}
    contract = {route_key(e.method, e.path): e for e in data.architecture.endpoints}
    expected = dict(contract)
    if data.task is not None:
        wanted = {route_key(*i.split(" ", 1)) for i in data.task.interfaces
                  if re.match(r"^[A-Za-z]+ /", i)}
        expected = {k: v for k, v in contract.items() if k in wanted}
    owner = data.task.files[0] if data.task and data.task.files else "(contract)"
    for key, endpoint in expected.items():
        if key not in present:
            issues.append(_issue("blocking", "missing_endpoint", owner,
                                 f"contract endpoint {endpoint.method.upper()} "
                                 f"{endpoint.path} is not implemented"))
    known = set(contract) | {route_key(*r.split(" ", 1)) for r in data.baseline_routes
                             if " " in r}
    for key, route in sorted(present.items()):
        if key not in known:
            issues.append(_issue("major", "unexpected_endpoint", route.file,
                                 f"{route.method.upper()} {route.path} is not in the "
                                 "architecture contract", route.line))
    return issues


def _scope(data: ReviewerInput) -> list[ReviewIssue]:
    if data.task is None:
        return []
    allowed = set(data.task.files)
    layout = data.architecture.file_layout if data.architecture else []
    dirs = {posixpath.dirname(p) for p in layout}
    issues = []
    for block in data.changed_files:
        if block.path in allowed:
            continue
        is_new = block.path not in data.previous_contents
        if is_new and (block.path in layout or posixpath.dirname(block.path) in dirs):
            continue
        issues.append(_issue("major", "scope", block.path,
                             f"{block.path} is outside task {data.task.id}'s files"))
    return issues


def _dependencies(data: ReviewerInput) -> list[ReviewIssue]:
    allowed = {d.lower().replace("_", "-") for d in data.allowed_dependencies}
    issues = []
    for block in data.changed_files:
        added = dependencies(block.path, block.content) - dependencies(
            block.path, data.previous_contents.get(block.path))
        for name in sorted(added - allowed):
            issues.append(_issue("major", "dependency", block.path,
                                 f"new dependency {name!r} is not in the plan"))
    return issues


def _sizes(data: ReviewerInput) -> list[ReviewIssue]:
    if data.index is None:
        return []
    changed = {b.path for b in data.changed_files}
    issues = []
    for symbol in data.index.symbols:
        length = symbol.end - symbol.start + 1
        if symbol.kind in ("function", "method") and symbol.path in changed and \
                length > data.max_function_lines:
            issues.append(_issue("minor", "size", symbol.path,
                                 f"{symbol.qualname} is {length} lines long "
                                 f"(limit {data.max_function_lines})", symbol.start))
    return issues


def static_review(data: ReviewerInput) -> list[ReviewIssue]:
    return (_safety(data) + _architecture(data) + _scope(data) + _dependencies(data)
            + _sizes(data))


def wants_llm(data: ReviewerInput) -> bool:
    return (data.complexity == Complexity.complex and data.llm_review_allowed
            and data.budget_remaining)


# ---- the agent ----------------------------------------------------------------------

class Reviewer(BaseAgent):
    name = AgentName.reviewer
    prompt_name = "reviewer"
    limits_key = "reviewer"

    async def run(self, data: ReviewerInput, ctx: AgentContext) -> ReviewReport:
        issues = static_review(data)
        if wants_llm(data) and data.changed_files:
            issues += await self._llm_review(data, issues, ctx)
        order = {"blocking": 0, "major": 1, "minor": 2}
        return ReviewReport(issues=sorted(issues, key=lambda i: order[i.severity]))

    async def _llm_review(self, data: ReviewerInput, found: list[ReviewIssue],
                          ctx: AgentContext) -> list[ReviewIssue]:
        parts = []
        if data.architecture is not None:
            criteria = data.task.criteria_ids if data.task else None
            parts.append(as_data("contract", spec_digest(None, data.architecture, criteria)))
        used = 0
        for block in data.changed_files:
            text = block.content[:LLM_FILE_CHARS]
            if used + len(text) > LLM_TOTAL_CHARS:
                break
            used += len(text)
            parts.append(as_data(f"file:{block.path}", text))
        if found:
            parts.append(as_data("static_findings", "\n".join(
                f"{i.severity} {i.category} {i.file}: {i.message}" for i in found)))
        parts.append("Review the changed files.")
        try:
            review = await self.call_structured(ctx, _LLMReview, "\n".join(parts))
        except ParseError as exc:
            log.warning("LLM review unusable; static findings kept: %s", exc,
                        extra={"fields": {"run_id": ctx.run_id, "ticket_key": ctx.ticket_key}})
            return []
        return [ReviewIssue(**i.model_dump(), source="llm") for i in review.issues]


__all__ = ["Reviewer", "dependencies", "route_key", "static_review", "wants_llm"]
