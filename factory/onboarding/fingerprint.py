"""Project fingerprint: the commit SHA when available, otherwise a content hash.

The content hash is sha256 over the sorted (relative path, size, mtime) of included
files. The profile cache key is `(project_id, fingerprint)`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path

from factory.onboarding.files import EXCLUDED_DIRS, FileEntry, walk


def content_hash(entries: Iterable[FileEntry]) -> str:
    digest = hashlib.sha256()
    for entry in sorted(entries, key=lambda e: e.relative):
        digest.update(f"{entry.relative}\0{entry.size}\0{entry.mtime_ns}\n".encode())
    return digest.hexdigest()


def fingerprint(root: Path, commit_sha: str | None = None, *,
                entries: Iterable[FileEntry] | None = None) -> str:
    """`commit_sha` when given; otherwise the content hash of the files under `root`."""
    if commit_sha:
        return commit_sha
    files = entries if entries is not None else walk(root, skip_dirs=EXCLUDED_DIRS,
                                                     skip_env=False)
    return content_hash(files)
