"""Tolerant parsing helpers for model output. The gateway never parses content;
callers (agents) use these. No reliance on JSON mode or function calling."""

from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from factory.core.errors import ParseError
from factory.schemas.llm import Message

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
