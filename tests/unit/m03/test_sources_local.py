"""T03-03 and T03-04: local copy with exclusions, source unchanged, allowed roots and
size limits (AC-M03-02, AC-M03-03)."""

from __future__ import annotations

import os

import pytest

from factory.core.policy import Limits
from factory.onboarding.sources import SourceRefused, clone_github, copy_local, init_new

from .conftest import tree_digest
from .gitutil import git, make_bare_repo


def _write(root, relative, text="x = 1\n"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "allowed" / "proj"
    _write(root, "app/main.py", "print('hi')\n")
    _write(root, "README.md", "# proj\n")
    for folder in (".venv", "venv", "node_modules", "bin", "obj", "target", "dist", "build",
                   "__pycache__", "app/__pycache__", "web/node_modules/lib"):
        _write(root, f"{folder}/junk.txt")
    for name in (".env", ".env.local", ".env.production"):
        _write(root, name, "PASSWORD=hunter2hunter2\n")
    _write(root, "big.bin", "a" * 3000)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "app/main.py")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
        "-m", "init")
    return root


def test_ac_m03_02_copy_skips_excluded(source, tmp_path):
    before = tree_digest(source)
    dest = tmp_path / "ws" / "p1" / "base"
    result = copy_local(source, dest, limits=Limits(max_file_kb=2),
                        allowed_roots=[tmp_path / "allowed"])
    copied = sorted(tree_digest(dest))
    assert copied == ["README.md", "app/main.py"]
    assert result.file_count == 2
    assert result.commit_sha == git(source, "rev-parse", "HEAD")
    assert tree_digest(source) == before


def test_ac_m03_02_source_never_modified(source, tmp_path):
    before = tree_digest(source)
    stat_before = {p: p.stat().st_mtime_ns for p in source.rglob("*") if p.is_file()}
    copy_local(source, tmp_path / "base", limits=Limits(), allowed_roots=[tmp_path])
    copy_local(source, tmp_path / "base", limits=Limits(), allowed_roots=[tmp_path])  # again
    assert tree_digest(source) == before
    assert {p: p.stat().st_mtime_ns for p in source.rglob("*") if p.is_file()} == stat_before


def _link_dir(target, link):
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        import _winapi  # Windows without symlink privilege: a junction needs none

        _winapi.CreateJunction(str(target), str(link))


def test_ac_m03_02_links_not_followed(source, tmp_path):
    outside = _write(tmp_path / "outside", "secret.txt", "outside\n")
    _link_dir(outside.parent, source / "linked")
    copy_local(source, tmp_path / "base", limits=Limits(), allowed_roots=[tmp_path])
    assert not (tmp_path / "base" / "linked").exists()
    assert "linked/secret.txt" not in tree_digest(tmp_path / "base")


def test_ac_m03_03_outside_allowed_roots_refused(source, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    with pytest.raises(SourceRefused) as info:
        copy_local(source, tmp_path / "base", limits=Limits(), allowed_roots=[other])
    assert info.value.reason == "not_allowed"
    assert not (tmp_path / "base").exists()


def test_ac_m03_03_no_allowed_roots_refuses_everything(source, tmp_path):
    with pytest.raises(SourceRefused) as info:
        copy_local(source, tmp_path / "base", limits=Limits(), allowed_roots=[])
    assert info.value.reason == "not_allowed"


def test_ac_m03_03_missing_folder_refused(tmp_path):
    with pytest.raises(SourceRefused) as info:
        copy_local(tmp_path / "nope", tmp_path / "base", limits=Limits(),
                   allowed_roots=[tmp_path])
    assert info.value.reason == "not_found"


def test_ac_m03_03_too_many_files_refused(source, tmp_path):
    with pytest.raises(SourceRefused) as info:
        copy_local(source, tmp_path / "base", limits=Limits(max_repo_files=1),
                   allowed_roots=[tmp_path])
    assert info.value.reason == "too_many_files"
    assert "limit 1" in info.value.detail
    assert not (tmp_path / "base").exists()


def test_ac_m03_03_too_large_refused(source, tmp_path):
    _write(source, "data.txt", "b" * 4000)
    with pytest.raises(SourceRefused) as info:
        copy_local(source, tmp_path / "base", limits=Limits(max_repo_mb=0.001),
                   allowed_roots=[tmp_path])
    assert info.value.reason == "too_large"


def test_ac_m03_03_oversized_clone_refused_and_removed(tmp_path):
    url, _ = make_bare_repo(tmp_path)
    with pytest.raises(SourceRefused) as info:
        clone_github(url, None, tmp_path / "base", limits=Limits(max_repo_files=1), token=None)
    assert info.value.reason == "too_many_files"
    assert not (tmp_path / "base").exists()


def test_ac_m03_03_workspaces_inside_source_not_copied(tmp_path, monkeypatch):
    from factory.core import settings as settings_mod

    root = tmp_path / "proj"
    _write(root, "main.py")
    _write(root, "workspaces/other/base/stolen.py")
    monkeypatch.setenv("FACTORY_WORKSPACES_DIR", str(root / "workspaces"))
    settings_mod.get_settings.cache_clear()
    try:
        copy_local(root, tmp_path / "base", limits=Limits(), allowed_roots=[tmp_path])
    finally:
        settings_mod.get_settings.cache_clear()
    assert sorted(tree_digest(tmp_path / "base")) == ["main.py"]


def test_init_new_copies_template(tmp_path):
    result = init_new(tmp_path / "base")
    assert (tmp_path / "base" / "app" / "main.py").is_file()
    assert result.commit_sha is None and result.file_count >= 10
    assert not list((tmp_path / "base").rglob("__pycache__"))
