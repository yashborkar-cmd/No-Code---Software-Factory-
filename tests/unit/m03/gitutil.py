"""Local git repositories for M03 tests: a bare repository served over file://."""

from __future__ import annotations

import subprocess
from pathlib import Path

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def git(cwd: Path, *args: str) -> str:
    import os

    env = {**os.environ, **ENV}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


def make_bare_repo(tmp: Path) -> tuple[str, dict[str, str]]:
    """A bare repository with `main` and `feature` branches. Returns (file URL, SHAs)."""
    work = tmp / "src_repo"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    (work / "app.py").write_text("def hello():\n    return 'main'\n", encoding="utf-8")
    (work / "requirements.txt").write_text("pytest\n", encoding="utf-8")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "main")
    shas = {"main": git(work, "rev-parse", "HEAD")}
    git(work, "checkout", "-q", "-b", "feature")
    (work / "feature.py").write_text("def feature():\n    return 1\n", encoding="utf-8")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "feature")
    shas["feature"] = git(work, "rev-parse", "HEAD")
    git(work, "checkout", "-q", "main")
    bare = tmp / "remote.git"
    git(tmp, "clone", "-q", "--bare", str(work), str(bare))
    return bare.as_uri(), shas
