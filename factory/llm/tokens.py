"""Token estimation. Used only for budget projections and for usage rows when the
provider gives no counts; such counts are always labelled `estimated`."""

from __future__ import annotations

import math
from collections.abc import Iterable

from factory.schemas.llm import Message

CHARS_PER_TOKEN = 4


def estimate(text: str) -> int:
    """`ceil(len(text) / 4)`."""
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def estimate_messages(messages: Iterable[Message]) -> int:
    """Estimated input tokens of a list of messages (content only)."""
    return sum(estimate(m.content) for m in messages)
