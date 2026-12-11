"""The outgoing secret check.

Before the zip is written, a branch is pushed or files are written back, the factory's own
diff (changed and added lines only) is scanned with `redaction`. A secret the factory
introduced blocks the push and the write-back; the zip is still built with the placeholder in
place of the value. Secrets that were already in the repository are reported, never changed.
Findings hold the kind, path, line and fingerprint, never the value.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from factory.core.policy import RedactionPolicy
from factory.core.redaction import redact
from factory.onboarding.files import HEAVY_DIRS
from factory.orchestration.workspaces import RunWorkspace, read_file
from factory.schemas.security import SecretFinding

ENV_EXAMPLES = (".example", ".sample", ".template", ".dist")
KEEP_OUT = HEAVY_DIRS | {".factory-backup"}


def is_secret_env_file(relative: str) -> bool:
    """`.env`, `.env.local`, ... but not `.env.example`: those never leave the workspace."""
    name = relative.rsplit("/", 1)[-1]
    if not (name == ".env" or name.startswith(".env.")):
        return False
    return not name.endswith(ENV_EXAMPLES)


def is_kept_out(relative: str) -> bool:
    return bool(set(relative.split("/")[:-1]) & KEEP_OUT) or is_secret_env_file(relative)


def factory_changes(ws: RunWorkspace) -> dict[str, str | None]:
    """Files of the run's `main/` that differ from `base/` (None: deleted), without
    dependency folders, caches and real `.env` files."""
    return {path: content for path, content in ws.changed_files().items()
            if not is_kept_out(path)}


@dataclass
class OutgoingCheck:
    introduced: list[SecretFinding] = field(default_factory=list)
    sanitized: dict[str, str] = field(default_factory=dict)     # path -> content, no secret

    @property
    def blocked(self) -> bool:
        return bool(self.introduced)


def added_lines(before: str | None, after: str) -> set[int]:
    """1-based numbers of the lines of `after` that are new compared with `before`."""
    new = after.splitlines()
    if before is None:
        return set(range(1, len(new) + 1))
    matcher = SequenceMatcher(None, before.splitlines(), new, autojunk=False)
    added: set[int] = set()
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            added.update(range(j1 + 1, j2 + 1))
    return added


def check_changes(changes: dict[str, str | None], base: Path,
                  policy: RedactionPolicy) -> OutgoingCheck:
    """Scan the added lines of every changed file (`base` holds the original files)."""
    result = OutgoingCheck()
    mapping: dict[str, str] = {}
    for path, after in sorted(changes.items()):
        if after is None:
            continue
        redacted = redact(after, "file", path, mapping=mapping, policy=policy)
        if not redacted.findings:
            continue
        added = added_lines(read_file(base, path), after)
        mine = [f for f in redacted.findings if f.line in added]
        if not mine:
            continue
        result.introduced.extend(mine)
        result.sanitized[path] = _only_added(after, redacted.text, added)
    return result


def _only_added(original: str, redacted: str, added: set[int]) -> str:
    """The original text with only the added lines taken from the redacted text. When a
    placeholder changed the line count (a private key block), the whole redacted text."""
    old, new = original.split("\n"), redacted.split("\n")
    if len(old) != len(new):
        return redacted
    pairs = enumerate(zip(old, new, strict=True), 1)
    return "\n".join(n if i in added else o for i, (o, n) in pairs)


__all__ = ["OutgoingCheck", "added_lines", "check_changes", "factory_changes",
           "is_kept_out", "is_secret_env_file"]
