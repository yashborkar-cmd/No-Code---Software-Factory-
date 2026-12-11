"""BaseAgent: the one way agents talk to the LLM.

- `call_structured`: call -> `extract_json` -> at most `retries.repair_calls` repair
  calls -> typed model, else `ParseError`.
- `call_code`: call -> file and edit blocks (M01 parsers) + the `### HANDOFF` note; one
  repair call when the answer holds no block at all.
- Both send one continuation when the output was truncated (`call_with_continuation`).

Every request carries the agent's prompt version, the policy's `max_tokens`, the run id
and the ticket key. Agents never call each other and never write tickets.
"""

from __future__ import annotations

import asyncio
import logging
import re
import types
import typing
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, ClassVar, Literal, TypeVar

from pydantic import BaseModel

from factory.agents.prompts import system_prompt
from factory.core.errors import ParseError, ProviderTimeout
from factory.core.interfaces import AgentContext
from factory.llm.parsing import (
    JSONParseError,
    call_with_continuation,
    extract_json,
    parse_edit_blocks,
    parse_file_blocks,
    repair_prompt,
)
from factory.schemas.code import EditBlock, FileBlock
from factory.schemas.common import AgentName
from factory.schemas.llm import LLMRequest, LLMResponse, Message

log = logging.getLogger(__name__)

M = TypeVar("M", bound=BaseModel)
HANDOFF_MARK = "### HANDOFF"
HANDOFF_MAX_LINES = 5
HANDOFF_MAX_CHARS = 400          # about 100 tokens
_HANDOFF_RE = re.compile(r"^###[ \t]*HANDOFF[ \t]*:?[ \t]*$", re.MULTILINE)
CODE_REPAIR = ("Your answer held no file or edit blocks. Reply again with the code only, "
               "as `### FILE:` or `### EDIT:` blocks each closed by `### END`, then "
               "`### HANDOFF` and at most 5 short lines.")


# ---- schema hints -------------------------------------------------------------------

def _type_hint(tp: Any, depth: int) -> Any:
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin in (typing.Union, types.UnionType):
        real = [a for a in args if a is not type(None)]
        inner = _type_hint(real[0], depth) if len(real) == 1 else "|".join(
            str(_type_hint(a, depth)) for a in real)
        return f"{inner}|null" if isinstance(inner, str) else inner
    if origin is Literal:
        return "|".join(str(a) for a in args)
    if origin in (list, set, tuple):
        return [_type_hint(args[0], depth)] if args else ["any"]
    if origin is dict or tp is dict:
        return "object"
    if isinstance(tp, type) and issubclass(tp, Enum):
        return "|".join(str(m.value) for m in tp)
    if isinstance(tp, type) and issubclass(tp, BaseModel):
        return _model_hint(tp, depth + 1) if depth < 4 else "object"
    return {str: "str", int: "int", float: "float", bool: "bool"}.get(tp, "any")


def _model_hint(model: type[BaseModel], depth: int = 0) -> dict[str, Any]:
    return {name: _type_hint(field.annotation, depth)
            for name, field in model.model_fields.items()}


def schema_hint(model: type[BaseModel], *, exclude: tuple[str, ...] = ()) -> str:
    """Field names and types only, as compact one-line JSON-like text."""
    import json

    hint = {k: v for k, v in _model_hint(model).items() if k not in exclude}
    return json.dumps(hint, separators=(",", ":"))


# ---- code output --------------------------------------------------------------------

@dataclass
class CodeOutput:
    files: list[FileBlock]
    edits: list[EditBlock]
    handoff_note: str
    raw: str
    messages: list[Message] = field(default_factory=list)   # the conversation so far
    prompt_version: str = ""


def split_handoff(text: str) -> tuple[str, str]:
    """(code part, handoff note): the note is the text after the last `### HANDOFF`,
    at most 5 non-empty lines and about 100 tokens."""
    matches = list(_HANDOFF_RE.finditer(text))
    if not matches:
        return text, ""
    last = matches[-1]
    lines = [ln.strip().lstrip("-* ").strip() for ln in text[last.end():].splitlines()]
    note = "\n".join([ln for ln in lines if ln][:HANDOFF_MAX_LINES])
    return text[:last.start()], note[:HANDOFF_MAX_CHARS]


def parse_code(text: str) -> CodeOutput:
    code, note = split_handoff(text)
    return CodeOutput(files=parse_file_blocks(code), edits=parse_edit_blocks(code),
                      handoff_note=note, raw=text)


# ---- the base class -----------------------------------------------------------------

class BaseAgent:
    name: ClassVar[AgentName]
    prompt_name: ClassVar[str]
    limits_key: ClassVar[str]

    # ---- requests ----------------------------------------------------------------

    def system_message(self, prompt_name: str | None = None,
                       values: dict[str, str] | None = None) -> tuple[Message, str]:
        """The system message and the prompt version. `values` fill `{name}` slots in
        the prompt file (plain replacement, so JSON braces stay as they are)."""
        text, version = system_prompt(prompt_name or self.prompt_name)
        for key, value in (values or {}).items():
            text = text.replace("{" + key + "}", value)
        return Message(role="system", content=text), version

    def messages(self, user_text: str, prompt_name: str | None = None,
                 values: dict[str, str] | None = None) -> tuple[list[Message], str]:
        system, version = self.system_message(prompt_name, values)
        return [system, Message(role="user", content=user_text)], version

    def request(self, ctx: AgentContext, messages: list[Message], *, prompt_version: str,
                limits_key: str | None = None,
                model_tier: Literal["cheap", "strong"] = "cheap") -> LLMRequest:
        limits = getattr(ctx.policy.agents, limits_key or self.limits_key)
        return LLMRequest(agent=self.name, messages=messages, max_tokens=limits.max_tokens,
                          model_tier=model_tier, prompt_version=prompt_version,
                          run_id=ctx.run_id, ticket_key=ctx.ticket_key)

    async def _send(self, ctx: AgentContext, request: LLMRequest,
                    limits_key: str | None) -> LLMResponse:
        timeout = getattr(ctx.policy.agents, limits_key or self.limits_key).timeout_s
        try:
            return await asyncio.wait_for(call_with_continuation(ctx.gateway, request),
                                          timeout)
        except TimeoutError as exc:
            raise ProviderTimeout(f"{self.name} call exceeded {timeout:g}s") from exc

    # ---- structured output ---------------------------------------------------------

    async def call_structured(self, ctx: AgentContext, model: type[M], user_text: str, *,
                              prompt_name: str | None = None, limits_key: str | None = None,
                              hint: str | None = None, values: dict[str, str] | None = None,
                              model_tier: Literal["cheap", "strong"] = "cheap") -> M:
        messages, version = self.messages(user_text, prompt_name, values)
        request = self.request(ctx, messages, prompt_version=version, limits_key=limits_key,
                               model_tier=model_tier)
        response = await self._send(ctx, request, limits_key)
        try:
            return extract_json(response.content, model)
        except JSONParseError as exc:
            errors = exc.errors
        for _ in range(ctx.policy.retries.repair_calls):
            log.info("repair call", extra={"fields": {"agent": self.name,
                                                      "run_id": ctx.run_id,
                                                      "ticket_key": ctx.ticket_key}})
            messages = [*messages, Message(role="assistant", content=response.content),
                        *repair_prompt(errors, hint or schema_hint(model))]
            request = request.model_copy(update={"messages": messages})
            response = await self._send(ctx, request, limits_key)
            try:
                return extract_json(response.content, model)
            except JSONParseError as exc:
                errors = exc.errors
        raise ParseError(f"{self.name}: output still invalid after repair: "
                         + "; ".join(errors[:5]))

    # ---- code output ---------------------------------------------------------------

    async def call_code(self, ctx: AgentContext, user_text: str, *,
                        prompt_name: str | None = None, limits_key: str | None = None,
                        values: dict[str, str] | None = None) -> CodeOutput:
        messages, version = self.messages(user_text, prompt_name, values)
        request = self.request(ctx, messages, prompt_version=version, limits_key=limits_key)
        response = await self._send(ctx, request, limits_key)
        output = parse_code(response.content)
        repairs = ctx.policy.retries.repair_calls
        if not output.files and not output.edits and repairs > 0:
            messages = [*messages, Message(role="assistant", content=response.content),
                        Message(role="user", content=CODE_REPAIR)]
            request = request.model_copy(update={"messages": messages})
            response = await self._send(ctx, request, limits_key)
            output = parse_code(response.content)
        if not output.files and not output.edits:
            raise ParseError(f"{self.name}: no file or edit blocks in the output")
        output.messages = messages
        output.prompt_version = version
        return output

    async def follow_up(self, ctx: AgentContext, previous: list[Message], answer: str,
                        user_text: str, *, prompt_version: str,
                        limits_key: str | None = None) -> str:
        """One more turn in an existing conversation (used for edit retries)."""
        messages = [*previous, Message(role="assistant", content=answer),
                    Message(role="user", content=user_text)]
        request = self.request(ctx, messages, prompt_version=prompt_version,
                               limits_key=limits_key)
        return (await self._send(ctx, request, limits_key)).content


__all__ = [
    "HANDOFF_MARK",
    "BaseAgent",
    "CodeOutput",
    "parse_code",
    "schema_hint",
    "split_handoff",
]
