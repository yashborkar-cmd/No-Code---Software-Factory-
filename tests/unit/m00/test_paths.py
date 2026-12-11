"""T00-08 / AC-M00-05: safe_join, is_allowed_source and workspace helpers."""

import os
from pathlib import Path

import pytest

from factory.core.errors import PathViolation
from factory.core.paths import (
    data_path,
    is_allowed_source,
    is_safe_relative,
    safe_join,
    task_workspace_dir,
    workspace_dir,
)

BAD = [
    "../x",
    "..\\x",
    "a/../../x",
    "a\\..\\..\\x",
    "a/../b",
    "/etc/passwd",
    "\\Windows\\System32",
    "C:\\Windows",
    "C:/Windows",
    "c:relative",
    "\\\\server\\share\\x",
    "//server/share/x",
    "",
    "   ",
    ".",
    "a/\x00b",
    "file.txt:stream",
]


@pytest.mark.parametrize("relative", BAD)
def test_ac_m00_05_rejects(tmp_path: Path, relative: str) -> None:
    with pytest.raises(PathViolation):
        safe_join(tmp_path, relative)
    assert not is_safe_relative(relative)


@pytest.mark.parametrize("relative", ["a.txt", "src/app/main.py", "src\\app\\main.py", "./x/y"])
def test_ac_m00_05_accepts(tmp_path: Path, relative: str) -> None:
    result = safe_join(tmp_path, relative)
    assert result.resolve().is_relative_to(tmp_path.resolve())


def test_ac_m00_05_rejects_symlink_leaving_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        if os.name != "nt":
            pytest.skip(f"symlinks unavailable on this machine: {exc}")
        import _winapi  # Windows without symlink privilege: a junction needs none

        _winapi.CreateJunction(str(outside), str(root / "link"))
    with pytest.raises(PathViolation):
        safe_join(root, "link/secret.txt")


def test_is_allowed_source(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    project = allowed / "proj"
    project.mkdir(parents=True)
    other = tmp_path / "other"
    other.mkdir()
    assert is_allowed_source(project, [allowed])
    assert not is_allowed_source(other, [allowed])
    assert not is_allowed_source(project, [])
    assert not is_allowed_source(tmp_path / "missing", [tmp_path])


def test_is_allowed_source_refuses_traversal(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    (tmp_path / "other").mkdir()
    assert not is_allowed_source(allowed / ".." / "other", [allowed])


def test_workspace_helpers(tmp_path: Path) -> None:
    assert workspace_dir("p1", root=tmp_path) == tmp_path.resolve() / "p1"
    assert workspace_dir("p1", "r1", root=tmp_path) == tmp_path.resolve() / "p1" / "runs" / "r1"
    assert task_workspace_dir("p1", "r1", "T1", root=tmp_path).name == "T1"
    assert data_path("recordings/x.json", root=tmp_path).name == "x.json"


@pytest.mark.parametrize("bad", ["../p", "a/b", "", "x" * 65, "p 1"])
def test_workspace_rejects_bad_ids(tmp_path: Path, bad: str) -> None:
    with pytest.raises(PathViolation):
        workspace_dir(bad, root=tmp_path)
