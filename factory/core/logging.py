"""Structured key=value logging with a redacting filter on every record.

Use `logging.getLogger(__name__)` and pass `extra={"run_id": ..., "ticket_key": ...,
"agent": ..., "fields": {...}}` for structured fields.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from factory.core.policy import RedactionPolicy
from factory.core.redaction import redact

STANDARD_FIELDS = ("run_id", "ticket_key", "agent")
WITHHELD = "[log text withheld: redaction failed]"


class RedactingFilter(logging.Filter):
    """Runs `factory.core.redaction.redact` on a record's message, exception text and
    fields, so logs get the same patterns as prompts (plus the secret-setting values).
    If redaction itself fails, the text is withheld (fail closed)."""

    def __init__(self, secret_values: Callable[[], Iterable[str]] | None = None,
                 policy: RedactionPolicy | None = None) -> None:
        super().__init__()
        self._secret_values = secret_values
        self._policy = policy

    def redact_text(self, text: str) -> str:
        try:
            values = None if self._secret_values is None else list(self._secret_values())
            return redact(text, "log", policy=self._policy, secret_values=values).text
        except Exception:
            return WITHHELD

    def _clean(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            return {k: self._clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(self._clean(v) for v in value)
        return self.redact_text(str(value)) if value is not None else None

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.redact_text(record.getMessage())
        record.args = None
        if record.exc_info:
            text = logging.Formatter().formatException(record.exc_info)
            record.exc_text = self.redact_text(text)
            record.exc_info = None
        if record.stack_info:
            record.stack_info = self.redact_text(record.stack_info)
        for name in STANDARD_FIELDS:
            if hasattr(record, name):
                setattr(record, name, self._clean(getattr(record, name)))
        if isinstance(getattr(record, "fields", None), dict):
            record.fields = self._clean(record.fields)
        return True


def _quote(value: Any) -> str:
    text = str(value)
    if text == "" or any(c in text for c in ' "=\n\t'):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    return text


class KeyValueFormatter(logging.Formatter):
    """`ts=... level=... logger=... msg="..." run_id=... key=value` on one line."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
        parts = [f"ts={ts}", f"level={record.levelname}", f"logger={record.name}",
                 f"msg={_quote(record.getMessage())}"]
        for name in STANDARD_FIELDS:
            value = getattr(record, name, None)
            if value is not None:
                parts.append(f"{name}={_quote(value)}")
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            parts.extend(f"{k}={_quote(v)}" for k, v in fields.items())
        line = " ".join(parts)
        if record.exc_text:
            line += " exc=" + _quote(record.exc_text)
        elif record.exc_info:
            line += " exc=" + _quote(self.formatException(record.exc_info))
        return line


def setup_logging(level: str | int = "INFO") -> logging.Handler:
    """Install the factory handler on the root logger (idempotent)."""
    root = logging.getLogger()
    for handler in root.handlers:
        if getattr(handler, "_factory_handler", False):
            root.setLevel(level)
            return handler
    handler = logging.StreamHandler(sys.stderr)
    handler._factory_handler = True  # type: ignore[attr-defined]
    handler.addFilter(RedactingFilter())
    handler.setFormatter(KeyValueFormatter())
    root.addHandler(handler)
    root.setLevel(level)
    return handler
