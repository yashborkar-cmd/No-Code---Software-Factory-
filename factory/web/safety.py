"""Sensitive-data warning for free text. All detection is `factory.core.redaction`; this
module only words the warning. Findings never hold values."""

from __future__ import annotations

from factory.core.policy import Policy
from factory.core.redaction import scan
from factory.schemas.security import SecretFinding

PHRASES = {
    "api_key": "an API key", "private_key": "a private key", "jwt": "a login token (JWT)",
    "bearer_token": "an access token", "connection_string": "a database connection string",
    "password": "a password", "high_entropy": "a secret-looking value",
    "email": "an email address", "phone": "a phone number", "custom": "a secret",
}


def kinds_of(findings: list[SecretFinding]) -> list[str]:
    return sorted({f.kind.value for f in findings})


def warning_message(findings: list[SecretFinding]) -> str:
    """Empty when nothing was found, else a sentence naming the kinds (never values)."""
    if not findings:
        return ""
    phrases = [PHRASES.get(kind, "a secret") for kind in kinds_of(findings)]
    named = phrases[0] if len(phrases) == 1 else ", ".join(phrases[:-1]) + " and " + phrases[-1]
    pronoun = "It" if len(findings) == 1 else "They"
    return (f"Looks like {named}. {pronoun} will be replaced with placeholders before anything "
            "is stored or sent to the model.")


def scan_text(text: str, policy: Policy) -> list[SecretFinding]:
    return scan(text or "", "request", policy=policy.redaction)


def scan_payload(findings: list[SecretFinding]) -> dict:
    return {"found": bool(findings), "kinds": kinds_of(findings),
            "message": warning_message(findings),
            "findings": [f.model_dump(mode="json") for f in findings]}
