"""T03-05: fingerprint and copy_workspace."""

from __future__ import annotations

import os

import pytest

from factory.onboarding.fingerprint import fingerprint
from factory.onboarding.sources import SourceError, copy_workspace


def _tree(root):
    (root / "app").mkdir(parents=True)
    (root / "app" / "main.py").write_text("x = 1\n", encoding="utf-8")
    (root / "README.md").write_text("# r\n", encoding="utf-8")
    return root


def test_commit_sha_wins(tmp_path):
    assert fingerprint(_tree(tmp_path / "a"), "f" * 40) == "f" * 40


def test_content_hash_stable_and_sensitive(tmp_path):
    root = _tree(tmp_path / "a")
    first = fingerprint(root)
    assert first == fingerprint(root) and len(first) == 64
    (root / "app" / "main.py").write_text("x = 22\n", encoding="utf-8")
    assert fingerprint(root) != first


def test_content_hash_ignores_excluded_folders(tmp_path):
    root = _tree(tmp_path / "a")
    first = fingerprint(root)
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.js").write_text("1", encoding="utf-8")
    assert fingerprint(root) == first


def test_content_hash_sees_mtime(tmp_path):
    root = _tree(tmp_path / "a")
    first = fingerprint(root)
    path = root / "README.md"
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 5_000_000_000))
    assert fingerprint(root) != first


def test_copy_workspace_skips_heavy_folders(tmp_path):
    src = _tree(tmp_path / "base")
    for heavy in ("node_modules/a", ".venv/lib", ".factory/deps", "__pycache__", ".git"):
        (src / heavy).mkdir(parents=True)
        (src / heavy / "f.txt").write_text("1", encoding="utf-8")
    dst = copy_workspace(src, tmp_path / "runs" / "r1")
    names = sorted(p.relative_to(dst).as_posix() for p in dst.rglob("*") if p.is_file())
    assert names == ["README.md", "app/main.py"]
    assert (src / "node_modules" / "a" / "f.txt").exists()  # source untouched


def test_copy_workspace_refuses_existing_destination(tmp_path):
    src = _tree(tmp_path / "base")
    (tmp_path / "dst").mkdir()
    with pytest.raises(SourceError):
        copy_workspace(src, tmp_path / "dst")


def test_base_dir_under_workspaces(tmp_path):
    from factory.core.errors import PathViolation
    from factory.onboarding.sources import base_dir

    assert base_dir("p1", tmp_path) == (tmp_path / "p1" / "base").resolve()
    with pytest.raises(PathViolation):
        base_dir("../x", tmp_path)
