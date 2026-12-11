"""The single sensitive-data guard. Deterministic: regexes and an entropy check, no LLM.

Used by the logging filter, the LLM gateway (M01, final checkpoint), onboarding (M03),
the request form (M06) and the delivery report (M07). No other module may keep its
own secret-detection regexes.

Raw secret values never leave this module: findings carry only the kind, location,
line, a 12-character SHA-256 fingerprint and the placeholder. A `mapping` (one dict
per run) maps fingerprints to placeholders so the same value always gets the same
placeholder within a run; it never holds values.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from factory.core.policy import RedactionPolicy
from factory.schemas.security import RedactionResult, SecretFinding, SecretKind

# ---- built-in patterns (order = priority when matches overlap) --------------------

_B = r"(?<![A-Za-z0-9_-])"  # left boundary for token-like values
_E = r"(?![A-Za-z0-9_-])"  # right boundary

PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----\s*(?P<v>[^-\s][\s\S]*?)\s*"
    r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")

PROVIDER_KEY_RES = [
    re.compile(_B + r"(?P<v>sk-ant-[A-Za-z0-9_-]{20,})" + _E),
    re.compile(_B + r"(?P<v>sk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,})" + _E),
    re.compile(_B + r"(?P<v>gh[pousr]_[A-Za-z0-9]{36,})" + _E),
    re.compile(_B + r"(?P<v>github_pat_[A-Za-z0-9_]{22,})" + _E),
    re.compile(r"(?<![A-Z0-9])(?P<v>(?:AKIA|ASIA)[0-9A-Z]{16})(?![A-Z0-9])"),
    re.compile(_B + r"(?P<v>AIza[0-9A-Za-z_-]{35})" + _E),
    re.compile(_B + r"(?P<v>xox[abp]-[A-Za-z0-9-]{10,})" + _E),
]

JWT_RE = re.compile(_B + r"(?P<v>eyJ[A-Za-z0-9_-]{4,}\.eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*)" + _E)

BEARER_RES = [
    re.compile(r"(?i)\bBearer[ \t]+(?P<v>[A-Za-z0-9._~+/=-]{8,})"),
    re.compile(r"(?i)\bAuthorization\s*[\"']?\s*[:=]\s*[\"']?(?:Basic|Token|Digest)\s+"
               r"(?P<v>[A-Za-z0-9._~+/=-]{8,})"),
]

CONNECTION_RE = re.compile(
    r"\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s:/@\"'`]+:(?P<v>[^\s@/\"'`]+)@[^\s\"'`]+")

_PASSWORD_NAME = r"pass(?:word|wd)|pwd"
_SECRET_NAME = r"secret|token|api[_-]?key|apikey|access[_-]?key|private[_-]?key|credential"
ASSIGN_RE = re.compile(
    r"(?i)(?P<name>[A-Za-z_][A-Za-z0-9_.-]*?(?:" + _PASSWORD_NAME + "|" + _SECRET_NAME + r")"
    r"[A-Za-z0-9_-]*)[\"']?(?P<op>[ \t]*[:=][ \t]*)"
    r"(?:\"(?P<dq>[^\"\n]*)\"|'(?P<sq>[^'\n]*)'|`(?P<bq>[^`\n]*)`|(?P<bare>[^\s\"'`,;#]+))")
_PASSWORD_NAME_RE = re.compile(r"(?i)" + _PASSWORD_NAME)

EMAIL_RE = re.compile(r"(?<![\w.+-])(?P<v>[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
                      r"\.[A-Za-z]{2,})(?![\w-])")
PHONE_RE = re.compile(
    r"(?<![\w+])(?P<v>(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{2,4}[\s.-])\d{3,4}[\s.-]\d{3,4})"
    r"(?![\w-])")

# ---- references and placeholders that are never secrets ---------------------------

_PLACEHOLDER_WORDS = {
    "changeme", "change_me", "change-me", "placeholder", "example", "password", "secret",
    "token", "null", "none", "nil", "true", "false", "todo", "tbd", "redacted", "dummy",
    "your_token", "your-token", "your_password", "your-password", "your_api_key",
    "your-api-key", "undefined", "empty", "string", "required",
}
_REFERENCE_RE = re.compile(
    r"^(?:\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*|<[^<>]*>|\{\{[^}]*\}\}|%\([^)]*\)s|"
    r"\[REDACTED:[a-z_]+_\d+\]|\*+|(?:os\.environ|os\.getenv|process\.env|env\(|getenv).*)$",
    re.IGNORECASE)
_CODE_EXPR_RE = re.compile(r"[()\[\]{}]|^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_]\w*$")


def _is_placeholder(value: str) -> bool:
    v = value.strip()
    if not v:
        return True
    if v.lower() in _PLACEHOLDER_WORDS or v.lower().startswith(("your-", "your_", "xxx")):
        return True
    if len(set(v.lower())) == 1:  # xxxx, ****, 0000
        return True
    return bool(_REFERENCE_RE.match(v))


def shannon_entropy(value: str) -> float:
    """Shannon entropy in bits per character."""
    if not value:
        return 0.0
    counts = Counter(value)
    total = len(value)
    return -sum(c / total * math.log2(c / total) for c in counts.values())


def fingerprint(value: str) -> str:
    """First 12 hex characters of the value's SHA-256 (the value itself is never kept)."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


# ---- detection ---------------------------------------------------------------------


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    kind: SecretKind


def _default_secret_values() -> list[str]:
    from factory.core.settings import get_settings

    try:
        return get_settings().secret_values()
    except Exception:
        return []


def _assignment_kind(match: re.Match[str], policy: RedactionPolicy) -> SecretKind | None:
    quoted = next((match.group(g) for g in ("dq", "sq", "bq") if match.group(g) is not None),
                  None)
    value = quoted if quoted is not None else match.group("bare")
    if value is None or len(value) < policy.min_secret_len or _is_placeholder(value):
        return None
    if quoted is None:
        if _CODE_EXPR_RE.search(value):
            return None  # a function call, subscript or attribute: code, not a literal
        if _IDENTIFIER_RE.match(value) and match.group("op").strip() == "=" \
                and match.group("op") != "=":
            return None  # `x = other_variable` in code
    if _PASSWORD_NAME_RE.search(match.group("name")):
        return SecretKind.password
    if shannon_entropy(value) >= policy.entropy_threshold:
        return SecretKind.high_entropy
    if re.search(r"[A-Za-z]", value) and re.search(r"\d", value) and " " not in value:
        return SecretKind.api_key
    return None


def _value_span(match: re.Match[str], group: str | None = None) -> tuple[int, int]:
    if group is None:
        names = [g for g in ("v", "dq", "sq", "bq", "bare", "secret")
                 if g in match.re.groupindex and match.group(g) is not None]
        group = names[0] if names else 0  # type: ignore[assignment]
    return match.start(group), match.end(group)


def _find_spans(text: str, policy: RedactionPolicy, secret_values: Iterable[str]) -> list[_Span]:
    candidates: list[_Span] = []

    def add(start: int, end: int, kind: SecretKind) -> None:
        value = text[start:end]
        if any(re.search(p, value) for p in policy.allow_patterns):
            return
        candidates.append(_Span(start, end, kind))

    for value in sorted({v for v in secret_values if v and len(v) >= policy.min_secret_len},
                        key=len, reverse=True):
        for m in re.finditer(re.escape(value), text):
            add(m.start(), m.end(), SecretKind.api_key)
    for m in PRIVATE_KEY_RE.finditer(text):
        add(*_value_span(m, "v"), SecretKind.private_key)
    for pattern in PROVIDER_KEY_RES:
        for m in pattern.finditer(text):
            add(*_value_span(m, "v"), SecretKind.api_key)
    for m in JWT_RE.finditer(text):
        add(*_value_span(m, "v"), SecretKind.jwt)
    for pattern in BEARER_RES:
        for m in pattern.finditer(text):
            value = m.group("v")
            if not _is_placeholder(value) and (re.search(r"\d", value) or len(value) >= 20):
                add(*_value_span(m, "v"), SecretKind.bearer_token)
    for m in CONNECTION_RE.finditer(text):
        if not _is_placeholder(m.group("v")):
            add(*_value_span(m, "v"), SecretKind.connection_string)
    for m in ASSIGN_RE.finditer(text):
        kind = _assignment_kind(m, policy)
        if kind is not None:
            add(*_value_span(m), kind)
    for pattern_text in policy.extra_patterns:
        pattern = re.compile(pattern_text)
        group = "secret" if "secret" in pattern.groupindex else 0
        for m in pattern.finditer(text):
            if m.group(group):
                add(m.start(group), m.end(group), SecretKind.custom)
    if policy.pii:
        for m in EMAIL_RE.finditer(text):
            add(*_value_span(m, "v"), SecretKind.email)
        for m in PHONE_RE.finditer(text):
            if sum(c.isdigit() for c in m.group("v")) >= 9:
                add(*_value_span(m, "v"), SecretKind.phone)

    # Earlier detectors win; a later span overlapping an accepted one is dropped.
    accepted: list[_Span] = []
    for span in candidates:
        if span.end > span.start and all(span.end <= a.start or span.start >= a.end
                                         for a in accepted):
            accepted.append(span)
    return sorted(accepted, key=lambda s: s.start)


def _placeholder_for(kind: SecretKind, print_: str, mapping: dict[str, str]) -> str:
    if print_ not in mapping:
        used = sum(1 for p in mapping.values() if p.startswith(f"[REDACTED:{kind.value}_"))
        mapping[print_] = f"[REDACTED:{kind.value}_{used + 1}]"
    return mapping[print_]


def redact(text: str, location: str, path: str | None = None,
           mapping: dict[str, str] | None = None, *, policy: RedactionPolicy | None = None,
           secret_values: Iterable[str] | None = None) -> RedactionResult:
    """Replace every secret in `text` with a placeholder such as `[REDACTED:api_key_1]`.

    `mapping` (fingerprint -> placeholder, one per run) keeps placeholders stable across
    calls. `policy` defaults to the built-in defaults; `secret_values` defaults to the
    values of the factory's own secret settings, which are always redacted.
    """
    policy = policy or RedactionPolicy()
    values = _default_secret_values() if secret_values is None else secret_values
    mapping = {} if mapping is None else mapping
    spans = _find_spans(text, policy, values)
    parts: list[str] = []
    findings: list[SecretFinding] = []
    cursor = 0
    for span in spans:
        print_ = fingerprint(text[span.start:span.end])
        placeholder = _placeholder_for(span.kind, print_, mapping)
        findings.append(SecretFinding(
            kind=span.kind, location=location, path=path,
            line=text.count("\n", 0, span.start) + 1, fingerprint=print_,
            placeholder=placeholder))
        parts.append(text[cursor:span.start])
        parts.append(placeholder)
        cursor = span.end
    parts.append(text[cursor:])
    return RedactionResult(text="".join(parts), findings=findings)


def scan(text: str, location: str, path: str | None = None, *,
         policy: RedactionPolicy | None = None,
         secret_values: Iterable[str] | None = None) -> list[SecretFinding]:
    """Report secrets in `text` without changing it (findings never hold values)."""
    return redact(text, location, path, policy=policy, secret_values=secret_values).findings
