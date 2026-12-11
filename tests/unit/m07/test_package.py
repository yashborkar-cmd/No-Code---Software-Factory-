"""T07-02 (AC-M07-01): the zip leaves out dependencies, caches and secrets."""

from __future__ import annotations

import zipfile
from pathlib import Path

from factory.delivery.package import build_zip

from .conftest import write


def tree(root: Path) -> None:
    write(root, "app/main.py", "print('hi')\n")
    write(root, "README.md", "# app\n")
    write(root, ".env", "SECRET=1\n")
    write(root, ".env.production", "SECRET=2\n")
    write(root, ".env.example", "SECRET=\n")
    write(root, "node_modules/x/index.js", "x")
    write(root, ".venv/lib/a.py", "x")
    write(root, "venv/lib/a.py", "x")
    write(root, "app/__pycache__/main.cpython-312.pyc", "x")
    write(root, ".pytest_cache/v/cache", "x")
    write(root, ".mypy_cache/x", "x")
    write(root, ".ruff_cache/x", "x")
    write(root, ".git/HEAD", "ref")
    write(root, ".factory-backup/r1/old.py", "x")
    write(root, "static/index.html", "<p>x</p>")


def names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        return z.namelist()


def test_ac_m07_01_zip_has_no_env_dependencies_or_caches(tmp_path):
    main = tmp_path / "main"
    tree(main)
    out = build_zip(main, tmp_path / "project.zip", report_markdown="# report\n")
    found = names(out)
    assert "app/main.py" in found and "static/index.html" in found
    assert ".env.example" in found
    bad = [n for n in found if n in (".env", ".env.production")
           or n.split("/")[0] in {"node_modules", ".venv", "venv", ".git", ".pytest_cache",
                                  ".mypy_cache", ".ruff_cache", ".factory-backup"}
           or "__pycache__" in n]
    assert bad == []


def test_zip_includes_the_report(tmp_path):
    main = tmp_path / "main"
    tree(main)
    out = build_zip(main, tmp_path / "project.zip", report_markdown="# report\n")
    with zipfile.ZipFile(out) as z:
        assert z.read("FACTORY_REPORT.md") == b"# report\n"


def test_replacements_are_written_instead_of_the_file(tmp_path):
    main = tmp_path / "main"
    tree(main)
    out = build_zip(main, tmp_path / "project.zip", report_markdown="r",
                    replacements={"app/main.py": "print('[REDACTED:api_key_1]')\n"})
    with zipfile.ZipFile(out) as z:
        assert z.read("app/main.py") == b"print('[REDACTED:api_key_1]')\n"
    assert (main / "app/main.py").read_text() == "print('hi')\n"      # workspace untouched


def test_zip_is_reproducible_and_overwrites(tmp_path):
    main = tmp_path / "main"
    tree(main)
    target = tmp_path / "project.zip"
    build_zip(main, target, report_markdown="r")
    first = target.read_bytes()
    build_zip(main, target, report_markdown="r")
    assert target.read_bytes() == first
    assert not list(tmp_path.glob("*.tmp"))
