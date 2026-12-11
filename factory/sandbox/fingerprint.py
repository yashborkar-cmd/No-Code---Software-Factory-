"""Stable failure fingerprints: the same failure hashes the same across runs.

Temp paths, timestamps, times, UUIDs, hex addresses and numbers are normalised away.
"""

from __future__ import annotations

import hashlib
import re

_RULES: list[tuple[re.Pattern[str], str]] = [
    # Temp paths (POSIX, macOS, Windows), up to the next whitespace or quote.
    (re.compile(r"(?:/private)?/var/folders/[^\s\"']*"), "<tmp>"),
    (re.compile(r"/tmp/[^\s\"']*"), "<tmp>"),
    (re.compile(r"[A-Za-z]:\\(?:[^\s\\\"']+\\)*?(?:Temp|tmp)\\[^\s\"']*", re.IGNORECASE),
     "<tmp>"),
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"),
     "<ts>"),
    (re.compile(r"\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?\b"), "<time>"),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                r"[0-9a-fA-F]{12}\b"), "<uuid>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "0x?"),
    (re.compile(r"\d+"), "N"),
    (re.compile(r"\s+"), " "),
]


def normalise(message: str) -> str:
    text = message
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text.strip()


def fingerprint(test_id: str, message: str) -> str:
    """sha1 of the test id and the normalised message (hex)."""
    return hashlib.sha1(f"{test_id}\n{normalise(message)}".encode()).hexdigest()
