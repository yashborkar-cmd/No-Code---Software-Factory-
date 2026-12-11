"""Tolerant parsing helpers for model output. The gateway never parses content;
callers (agents) use these. No reliance on JSON mode or function calling."""

from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from factory.core.errors import ParseError
from factory.core.interfaces import LLMGateway
from factory.core.paths import is_safe_relative
from factory.schemas.code import EditBlock, FileBlock
from factory.schemas.common import TokenSource
from factory.schemas.llm import LLMRequest, LLMResponse, Message

M = TypeVar("M", bound=BaseModel)

_FENCE_RE = re.compile(r"```[ \t]*(?:json|JSON)[ \t]*\r?\n(?P<body>[\s\S]*?)```")


class JSONParseError(ParseError):
    """`extract_json` failure; `errors` lists what was wrong (no input values)."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("invalid JSON output: " + "; ".join(errors))


def _outermost_object(text: str) -> str | None:
    """The first balanced `{...}` in `text`, honouring JSON strings."""
    start = text.find("{")
    while start != -1:
        depth, in_str, escape = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
        start = text.find("{", start + 1)
    return None


def _clean_json(text: str) -> str:
    """Remove `//` and `/* */` comments and trailing commas outside strings."""
    out: list[str] = []
    i, n, in_str = 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
        elif ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1  # trailing comma: drop it
            else:
                out.append(ch)
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def extract_json(text: str, model: type[M]) -> M:
    """Find the first fenced ```json block, else the outermost `{...}`; strip
    comments and trailing commas; validate against `model`.

    Raises `JSONParseError` (a `ParseError`) with useful errors.
    """
    fence = _FENCE_RE.search(text)
    candidate = fence.group("body") if fence else _outermost_object(text)
    if candidate is None or not candidate.strip():
        raise JSONParseError(["no JSON object found in the output"])
    if fence and "{" in candidate and not candidate.strip().startswith("{"):
        candidate = _outermost_object(candidate) or candidate
    cleaned = _clean_json(candidate)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise JSONParseError([f"JSON syntax error: {exc.msg} at line {exc.lineno} "
                              f"column {exc.colno}"]) from exc
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        errors = [f"{'.'.join(str(p) for p in err['loc']) or '(root)'}: {err['msg']}"
                  for err in exc.errors()]
        raise JSONParseError(errors) from exc


def repair_prompt(errors: list[str] | str, schema_hint: str) -> list[Message]:
    """A short follow-up asking for the corrected JSON only.

    Append it to the original conversation (after the assistant's answer). Callers
    send at most `policy.retries.repair_calls` repairs.
    """
    if isinstance(errors, str):
        errors = [errors]
    listed = "\n".join(f"- {e}" for e in errors[:20])
    return [Message(role="user", content=(
        "Your previous answer could not be parsed.\n"
        f"Problems:\n{listed}\n"
        f"Expected JSON shape:\n{schema_hint}\n"
        "Reply with the corrected JSON object only, in one ```json block, nothing else."))]


# ---- file and edit blocks -----------------------------------------------------------

_FILE_RE = re.compile(r"^###[ \t]*FILE:[ \t]*(?P<path>.+?)[ \t]*$")
_EDIT_RE = re.compile(r"^###[ \t]*EDIT:[ \t]*(?P<path>.+?)[ \t]*$")
_END_RE = re.compile(r"^###[ \t]*END[ \t]*$")
_SEARCH, _DIVIDER, _REPLACE = "<<<<<<< SEARCH", "=======", ">>>>>>> REPLACE"


def _check_block_path(raw: str) -> str:
    path = raw.strip().strip("`\"'")
    if not is_safe_relative(path):
        raise ParseError(f"unsafe path in block (must be relative, no '..'): {path[:200]!r}")
    return path.replace("\\", "/")


def _strip_fence(lines: list[str]) -> list[str]:
    """Models often wrap block content in a code fence; drop it when it wraps everything."""
    if len(lines) >= 2 and lines[0].lstrip().startswith("```") and lines[-1].strip() == "```":
        return lines[1:-1]
    return lines


def _join(lines: list[str]) -> str:
    return "\n".join(lines) + ("\n" if lines else "")


def parse_file_blocks(text: str) -> list[FileBlock]:
    """Blocks of `### FILE: <path>` ... `### END`. Paths must be clean relative paths."""
    blocks: list[FileBlock] = []
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        match = _FILE_RE.match(lines[i])
        if not match:
            i += 1
            continue
        path = _check_block_path(match.group("path"))
        body: list[str] = []
        i += 1
        while i < len(lines) and not _END_RE.match(lines[i]):
            if _FILE_RE.match(lines[i]):
                raise ParseError(f"file block for {path!r} has no '### END'")
            body.append(lines[i])
            i += 1
        if i >= len(lines):
            raise ParseError(f"file block for {path!r} has no '### END'")
        blocks.append(FileBlock(path=path, content=_join(_strip_fence(body))))
        i += 1
    return blocks


def parse_edit_blocks(text: str) -> list[EditBlock]:
    """Blocks of `### EDIT: <path>` / `<<<<<<< SEARCH` / `=======` / `>>>>>>> REPLACE` /
    `### END`. One EDIT block may hold several SEARCH/REPLACE pairs."""
    edits: list[EditBlock] = []
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        match = _EDIT_RE.match(lines[i])
        if not match:
            i += 1
            continue
        path = _check_block_path(match.group("path"))
        i += 1
        pairs = 0
        while True:
            while i < len(lines) and not lines[i].strip():
                i += 1
            if i >= len(lines):
                raise ParseError(f"edit block for {path!r} has no '### END'")
            line = lines[i].strip()
            if _END_RE.match(line):
                i += 1
                break
            if line.startswith("```"):
                i += 1
                continue
            if line != _SEARCH:
                raise ParseError(f"edit block for {path!r}: expected '{_SEARCH}'")
            search, replace = [], []
            i += 1
            while i < len(lines) and lines[i].strip() != _DIVIDER:
                search.append(lines[i])
                i += 1
            i += 1
            while i < len(lines) and lines[i].strip() != _REPLACE:
                replace.append(lines[i])
                i += 1
            if i >= len(lines):
                raise ParseError(f"edit block for {path!r}: missing '{_REPLACE}'")
            i += 1
            if not search:
                raise ParseError(f"edit block for {path!r}: empty SEARCH section")
            edits.append(EditBlock(path=path, search=_join(search), replace=_join(replace)))
            pairs += 1
        if pairs == 0:
            raise ParseError(f"edit block for {path!r} has no SEARCH/REPLACE pair")
    return edits


# ---- truncation ---------------------------------------------------------------------

TRUNCATED_REASONS = frozenset({"length", "max_tokens"})
CONTINUE_PROMPT = "Continue exactly where you stopped. Do not repeat anything."
_SOURCE_RANK = {TokenSource.provider: 0, TokenSource.estimated: 1, TokenSource.unknown: 2}


def is_truncated(resp: LLMResponse) -> bool:
    """True when the model stopped because it ran out of output tokens."""
    return (resp.finish_reason or "").lower() in TRUNCATED_REASONS


def _add(a: int | None, b: int | None) -> int | None:
    return None if a is None or b is None else a + b


def merge_continuation(first: LLMResponse, second: LLMResponse) -> LLMResponse:
    """Concatenate a response and its continuation; token counts add up, the token
    source is the less certain of the two."""
    source = max(first.token_source, second.token_source, key=lambda s: _SOURCE_RANK[s])
    return first.model_copy(update={
        "content": first.content + second.content,
        "input_tokens": _add(first.input_tokens, second.input_tokens),
        "output_tokens": _add(first.output_tokens, second.output_tokens),
        "total_tokens": _add(first.total_tokens, second.total_tokens),
        "token_source": source,
        "latency_ms": first.latency_ms + second.latency_ms,
        "finish_reason": second.finish_reason,
        "provider_meta": {**first.provider_meta, "continuations": 1},
        "cached": first.cached and second.cached,
    })


async def call_with_continuation(gateway: LLMGateway, request: LLMRequest) -> LLMResponse:
    """Call the gateway; if the output was truncated, send exactly one continuation
    ("continue exactly where you stopped") and concatenate the two parts."""
    first = await gateway.call(request)
    if not is_truncated(first):
        return first
    follow_up = request.model_copy(update={"messages": [
        *request.messages,
        Message(role="assistant", content=first.content),
        Message(role="user", content=CONTINUE_PROMPT),
    ]})
    second = await gateway.call(follow_up)
    return merge_continuation(first, second)
