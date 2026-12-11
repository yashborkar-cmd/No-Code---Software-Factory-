"""Developer: one task in, a `CodeChange` out.

Build mode (`DeveloperInput`): file blocks for new files and rewrites, edit blocks for
existing files, a `### HANDOFF` note. Fix mode (`DeveloperFixInput`): only the failure
context goes into the prompt, and only edit blocks come back.

Checks on the output (never trusted as is):
- paths: the task's files, plus new files inside the layout (build mode) or the files
  named by the failures and snippets (fix mode); anything else is rejected;
- edit blocks: the SEARCH text must occur exactly once in the current file; otherwise one
  retry with the current content of that region, then `OutputRejected`.

The agent reads the task workspace to check edits; it never writes files.
"""

from __future__ import annotations

import logging
import posixpath
from dataclasses import dataclass
from pathlib import Path

from factory.agents.base import BaseAgent, CodeOutput, parse_code
from factory.agents.context import as_data, code_context, language_brief, spec_digest
from factory.agents.types import DeveloperFixInput, DeveloperInput, OutputRejected
from factory.core.errors import ParseError, PathViolation
from factory.core.interfaces import AgentContext
from factory.core.paths import safe_join
from factory.core.redaction import redact
from factory.schemas.code import CodeChange, EditBlock
from factory.schemas.common import AgentName

log = logging.getLogger(__name__)

CODE_CONTEXT_CHARS = 6000
FIX_CONTEXT_CHARS = 4000
WHOLE_FILE_MAX_CHARS = 3000      # existing task files up to this size go in whole
TRACE_TAIL_LINES = 15
REGION_CONTEXT_LINES = 15


# ---- workspace reads ----------------------------------------------------------------

def _read(workspace: str | None, path: str) -> str | None:
    if not workspace:
        return None
    try:
        file = safe_join(Path(workspace), path)
    except PathViolation:
        return None
    if not file.is_file():
        return None
    return file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def _region(content: str, search: str) -> str:
    """The part of the file the SEARCH text was probably aimed at."""
    lines = content.split("\n")
    anchor = next((ln.strip() for ln in search.split("\n") if ln.strip()), "")
    hit = next((i for i, ln in enumerate(lines) if anchor and anchor in ln), None)
    if hit is None:
        return "\n".join(lines[:4 * REGION_CONTEXT_LINES])
    first = max(0, hit - REGION_CONTEXT_LINES)
    return "\n".join(lines[first:hit + REGION_CONTEXT_LINES + len(search.split("\n"))])


# ---- checks -------------------------------------------------------------------------

@dataclass
class EditProblem:
    edit: EditBlock
    reason: str
    region: str | None


def check_edits(edits: list[EditBlock], workspace: str | None) -> list[EditProblem]:
    """Each SEARCH must occur exactly once in the file as it stands after the edits
    before it (several edits to one file apply in order)."""
    problems: list[EditProblem] = []
    current: dict[str, str | None] = {}
    for edit in edits:
        if edit.path not in current:
            current[edit.path] = _read(workspace, edit.path)
        content = current[edit.path]
        if content is None:
            problems.append(EditProblem(edit, "file does not exist", None))
            continue
        count = content.count(edit.search)
        if count == 1:
            current[edit.path] = content.replace(edit.search, edit.replace, 1)
        else:
            reason = "SEARCH text not found" if count == 0 else (
                f"SEARCH text found {count} times (ambiguous)")
            problems.append(EditProblem(edit, reason, _region(content, edit.search)))
    return problems


def _layout_dirs(layout: list[str]) -> set[str]:
    dirs = {posixpath.dirname(p) for p in layout}
    dirs |= {p.rstrip("/") for p in layout if p.endswith("/")}
    return dirs


def check_scope(output: CodeOutput, allowed: set[str], layout: list[str],
                workspace: str | None) -> None:
    """Raise `OutputRejected` for any path outside the task's scope."""
    dirs = _layout_dirs(layout)
    bad: list[str] = []
    for block in output.files:
        if block.path in allowed:
            continue
        is_new = _read(workspace, block.path) is None
        in_layout = block.path in layout or posixpath.dirname(block.path) in dirs
        if not (is_new and in_layout):
            bad.append(block.path)
    bad += [e.path for e in output.edits if e.path not in allowed]
    if bad:
        raise OutputRejected("paths outside the task's scope: "
                             + ", ".join(sorted(set(bad))[:10]))


# ---- prompts ------------------------------------------------------------------------

def _file_section(path: str, content: str) -> str:
    return as_data(f"file:{path}", redact(content, "file", path=path).text)


def build_prompt(data: DeveloperInput, profile) -> str:
    task = data.task
    parts = [f"TASK {task.id} [{task.kind}]: {task.title}",
             f"Files: {', '.join(task.files) or '(new files only)'}",
             f"Interfaces: {', '.join(task.interfaces) or '-'}"]
    if data.file_layout:
        parts.append(f"Layout (new files allowed here): {', '.join(data.file_layout)}")
    parts.append(language_brief(profile))
    digest = spec_digest(data.requirements, data.architecture, task.criteria_ids or None)
    if digest:
        parts.append(as_data("spec", digest))
    covered = {ref.path for ref in data.code_refs}
    for path in task.files:
        content = _read(data.workspace, path)
        if content is not None and path not in covered and len(content) <= WHOLE_FILE_MAX_CHARS:
            parts.append(_file_section(path, content))
    snippets = code_context(profile, data.code_refs, CODE_CONTEXT_CHARS,
                            root=data.workspace)
    if snippets:
        parts.append(as_data("code", snippets))
    for dep_id, note in sorted(data.handoff_notes.items()):
        parts.append(as_data(f"handoff:{dep_id}", note))
    parts.append("Write the code for this task now.")
    return "\n".join(parts)


def _trace_tail(trace: str) -> str:
    return "\n".join(trace.splitlines()[-TRACE_TAIL_LINES:])


def fix_prompt(data: DeveloperFixInput) -> str:
    failures = []
    for f in data.failures:
        where = f"{f.file}:{f.line}" if f.file else "-"
        failures.append(f"test: {f.test_id}\nat: {where}\nmessage: {f.message}\n"
                        f"trace:\n{_trace_tail(f.trace_tail)}")
    parts = [f"TASK {data.task.id}: {data.task.title}",
             as_data("failures", "\n\n".join(failures))]
    if data.criteria:
        parts.append(as_data("criteria", "\n".join(
            f"{c.id}: Given {c.given}; when {c.when}; then {c.then}" for c in data.criteria)))
    snippets = code_context(None, data.snippets, FIX_CONTEXT_CHARS, root=data.workspace)
    if snippets:
        parts.append(as_data("code", snippets))
    if data.previous_summary:
        parts.append(as_data("previous_attempt", data.previous_summary))
    parts.append("Fix the failures with edit blocks only.")
    return "\n".join(parts)


def retry_prompt(problems: list[EditProblem]) -> str:
    parts = ["These edit blocks could not be applied. Reply with corrected edit blocks for "
             "them only; copy SEARCH text exactly from the current content below."]
    for p in problems:
        parts.append(f"{p.edit.path}: {p.reason}")
        if p.region is not None:
            parts.append(_file_section(p.edit.path, p.region))
    return "\n".join(parts)


# ---- the agent ----------------------------------------------------------------------

class Developer(BaseAgent):
    name = AgentName.developer
    prompt_name = "developer"
    limits_key = "developer"

    async def run(self, data: DeveloperInput | DeveloperFixInput,
                  ctx: AgentContext) -> CodeChange:
        if isinstance(data, DeveloperFixInput):
            return await self.fix(data, ctx)
        return await self.build(data, ctx)

    async def build(self, data: DeveloperInput, ctx: AgentContext) -> CodeChange:
        output = await self.call_code(ctx, build_prompt(data, ctx.profile))
        allowed = set(data.task.files)
        check_scope(output, allowed, data.file_layout, data.workspace)
        output = await self._checked_edits(ctx, output, data.workspace, "developer")
        check_scope(output, allowed, data.file_layout, data.workspace)
        return CodeChange(files=output.files, edits=output.edits,
                          handoff_note=output.handoff_note)

    async def fix(self, data: DeveloperFixInput, ctx: AgentContext) -> CodeChange:
        output = await self.call_code(ctx, fix_prompt(data), prompt_name="developer_fix",
                                      limits_key="developer_fix")
        if output.files:
            raise OutputRejected("fix mode accepts edit blocks only, got file blocks for "
                                 + ", ".join(b.path for b in output.files[:5]))
        allowed = set(data.task.files) | {ref.path for ref in data.snippets}
        allowed |= {f.file.replace("\\", "/") for f in data.failures if f.file}
        check_scope(output, allowed, [], data.workspace)
        output = await self._checked_edits(ctx, output, data.workspace, "developer_fix")
        check_scope(output, allowed, [], data.workspace)
        return CodeChange(files=[], edits=output.edits, handoff_note=output.handoff_note)

    async def _checked_edits(self, ctx: AgentContext, output: CodeOutput,
                             workspace: str | None, limits_key: str) -> CodeOutput:
        problems = check_edits(output.edits, workspace)
        if not problems:
            return output
        log.info("edit retry", extra={"fields": {"agent": self.name, "run_id": ctx.run_id,
                                                 "ticket_key": ctx.ticket_key,
                                                 "problems": len(problems)}})
        answer = await self.follow_up(ctx, output.messages, output.raw, retry_prompt(problems),
                                      prompt_version=output.prompt_version,
                                      limits_key=limits_key)
        try:
            replacements = parse_code(answer).edits
        except ParseError as exc:
            raise OutputRejected(f"edit retry unparseable: {exc}") from exc
        bad = {id(p.edit) for p in problems}
        good = [e for e in output.edits if id(e) not in bad]
        merged = CodeOutput(files=output.files, edits=good + replacements,
                            handoff_note=output.handoff_note, raw=output.raw,
                            messages=output.messages, prompt_version=output.prompt_version)
        still = check_edits(merged.edits, workspace)
        if still or not replacements:
            reasons = "; ".join(f"{p.edit.path}: {p.reason}" for p in still) or "no edits"
            raise OutputRejected(f"edit blocks rejected after one retry: {reasons}")
        return merged


__all__ = ["Developer", "build_prompt", "check_edits", "check_scope",
           "fix_prompt"]
