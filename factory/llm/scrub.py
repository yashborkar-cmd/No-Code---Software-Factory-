"""Replace the factory's own secret-setting values in provider output, using the
placeholder the redactor assigns (no detection logic of its own)."""

from __future__ import annotations

from collections.abc import Iterable

from factory.core.policy import RedactionPolicy
from factory.core.redaction import redact


def scrub_setting_values(text: str, values: Iterable[str], *,
                         mapping: dict[str, str] | None = None,
                         policy: RedactionPolicy | None = None) -> str:
    policy = policy or RedactionPolicy()
    for value in values:
        if len(value) < policy.min_secret_len or value not in text:
            continue
        placeholder = redact(value, "response", mapping=mapping, policy=policy,
                             secret_values=[value]).text
        text = text.replace(value, placeholder)
    return text
