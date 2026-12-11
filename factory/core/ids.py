"""Identifiers: random ids, project keys and ticket keys."""

from __future__ import annotations

import re
import uuid

from factory.core.errors import ContractError

PROJECT_KEY_RE = re.compile(r"^[A-Z]{2,5}$")
TICKET_KEY_RE = re.compile(r"^([A-Z]{2,5})-([1-9][0-9]*)$")


def new_id() -> str:
    """A random 32-character hex id (uuid4)."""
    return uuid.uuid4().hex


def is_project_key(key: str) -> bool:
    return isinstance(key, str) and bool(PROJECT_KEY_RE.match(key))


def validate_project_key(key: str) -> str:
    """Return `key` if it is 2-5 capital letters, else raise ContractError."""
    if not is_project_key(key):
        raise ContractError(f"invalid project key {key!r}: expected 2-5 capital letters")
    return key


def suggest_project_key(name: str) -> str:
    """Derive a project key from a name: initials, else the first letters ("Leave
    management" -> "LM", "billing" -> "BIL")."""
    words = re.findall(r"[A-Za-z]+", name)
    if len(words) >= 2:
        key = "".join(w[0] for w in words)[:5].upper()
    elif words:
        key = words[0][:3].upper()
    else:
        key = ""
    return key if is_project_key(key) else "PRJ"


def ticket_key(project_key: str, number: int) -> str:
    validate_project_key(project_key)
    if number < 1:
        raise ContractError(f"ticket number must be positive, got {number}")
    return f"{project_key}-{number}"


def parse_ticket_key(key: str) -> tuple[str, int]:
    """`"LM-6"` -> `("LM", 6)`; raise ContractError on anything else."""
    match = TICKET_KEY_RE.match(key) if isinstance(key, str) else None
    if not match:
        raise ContractError(f"invalid ticket key {key!r}")
    return match.group(1), int(match.group(2))
