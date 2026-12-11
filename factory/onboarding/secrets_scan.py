"""Secret scan of a project workspace through the single redactor (`core/redaction.py`).

Every text file is scanned, `.env*` files from a clone included (they are left out of the
index). Findings carry kind, path, line, fingerprint and placeholder, never the value.
The workspace files are not changed: the project still builds and tests in the sandbox,
and everything that leaves onboarding for a prompt is redacted on the way out.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from factory.core.policy import RedactionPolicy
from factory.core.redaction import scan
from factory.onboarding.files import ANALYSIS_SKIP_DIRS, is_text_file, read_text, walk
from factory.schemas.security import SecretFinding

MAX_SCAN_FILE_BYTES = 1024 * 1024


def scan_workspace(base: Path, *, policy: RedactionPolicy | None = None) -> list[SecretFinding]:
    findings: list[SecretFinding] = []
    for entry in walk(Path(base), skip_dirs=ANALYSIS_SKIP_DIRS, skip_env=False,
                      max_file_bytes=MAX_SCAN_FILE_BYTES):
        path = Path(base) / entry.relative
        if not is_text_file(path):
            continue
        findings += scan(read_text(path), "file", path=entry.relative, policy=policy)
    return sorted(findings, key=lambda f: (f.path or "", f.line or 0))


def counts(findings: list[SecretFinding]) -> dict[str, int]:
    """Findings per `SecretKind`, for the `onboarding.secrets_found` event."""
    return dict(sorted(Counter(f.kind.value for f in findings).items()))
