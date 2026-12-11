"""`project.zip`: the final `main/` workspace without dependency folders, caches or secrets,
plus the report. Built with fixed timestamps so the same input gives the same bytes."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

from factory.delivery.outgoing import KEEP_OUT, is_secret_env_file
from factory.onboarding.files import walk

EXTRA_SKIP_DIRS = frozenset({".cache", "htmlcov", ".tox", ".idea", ".vscode"})
SKIP_SUFFIXES = (".pyc", ".pyo")
REPORT_NAME = "FACTORY_REPORT.md"
FIXED_DATE = (1980, 1, 1, 0, 0, 0)


def package_files(main: Path) -> list[str]:
    """Relative paths that go into the zip."""
    found: list[str] = []
    for entry in walk(main, skip_dirs=KEEP_OUT | EXTRA_SKIP_DIRS, skip_env=False):
        rel = entry.relative
        if is_secret_env_file(rel) or rel.endswith(SKIP_SUFFIXES) or rel == REPORT_NAME:
            continue
        found.append(rel)
    return found


def build_zip(main: Path, target: Path, *, report_markdown: str,
              replacements: dict[str, str] | None = None) -> Path:
    """Write `target`. `replacements` maps a path to the text to store instead of the file
    (the sanitised version of a file that holds a secret introduced by the factory)."""
    replacements = replacements or {}
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in package_files(main):
            info = zipfile.ZipInfo(rel, FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            data = (replacements[rel].encode("utf-8") if rel in replacements
                    else (main / rel).read_bytes())
            archive.writestr(info, data)
        info = zipfile.ZipInfo(REPORT_NAME, FIXED_DATE)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        archive.writestr(info, report_markdown.encode("utf-8"))
    os.replace(temp, target)
    return target


__all__ = ["REPORT_NAME", "build_zip", "package_files"]
