"""Project sources: GitHub clone, local folder copy, new project from the template.

Every source lands in `workspaces/<project_id>/base/`. The original folder or repository
is never modified. `GITHUB_TOKEN` is passed to git through `GIT_CONFIG_*` environment
variables as an HTTP header, and only for github.com: never in the command line, the
remote URL, logs or error messages.
"""

from __future__ import annotations

import base64
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from factory.core.errors import FactoryError
from factory.core.paths import is_allowed_source, safe_join
from factory.core.policy import Limits
from factory.core.redaction import redact
from factory.onboarding.files import (
    EXCLUDED_DIRS,
    HEAVY_DIRS,
    FileEntry,
    is_link,
    long_path,
    walk,
)

log = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parents[2] / "templates" / "fastapi_sqlite"
GIT_TIMEOUT_S = 300
_SHA_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_BRANCH_RE = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$")
_TOKEN_HOSTS = {"github.com", "www.github.com"}


class SourceError(FactoryError):
    """The source could not be fetched (clone failure, unreadable folder)."""


class SourceRefused(SourceError):
    """The source is not allowed or too large. `reason` is recorded on the epic; no
    human alert is raised."""

    def __init__(self, reason: str, detail: str) -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"source refused ({reason}): {detail}")


@dataclass(frozen=True)
class SourceResult:
    base: Path
    commit_sha: str | None
    file_count: int
    size_bytes: int


def base_dir(project_id: str, workspaces_root: Path) -> Path:
    """`<workspaces>/<project_id>/base`."""
    from factory.core.paths import workspace_dir

    return safe_join(workspace_dir(project_id, root=workspaces_root), "base")


def check_limits(entries: list[FileEntry], limits: Limits) -> None:
    files = len(entries)
    size = sum(e.size for e in entries)
    if files > limits.max_repo_files:
        raise SourceRefused("too_many_files",
                            f"{files} files, limit {limits.max_repo_files}")
    if size > limits.max_repo_mb * 1024 * 1024:
        raise SourceRefused("too_large",
                            f"{size / 1024 / 1024:.1f} MB, limit {limits.max_repo_mb} MB")


def clear_dir(path: Path) -> None:
    """Remove a workspace folder (git marks pack files read-only on Windows)."""
    if is_link(path):
        path.unlink()
    elif path.exists():
        if sys.version_info >= (3, 12):
            shutil.rmtree(long_path(path), onexc=_force_remove)
        else:  # pragma: no cover - Python 3.11
            shutil.rmtree(long_path(path), onerror=_force_remove)


def _force_remove(func, path, _exc) -> None:
    os.chmod(path, 0o700)
    func(path)


# ---- GitHub ------------------------------------------------------------------------


def _scrub(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return redact(text, "log").text


def safe_url(url: str) -> str:
    """The URL without user info, for logs and records."""
    parts = urlsplit(url)
    if parts.username or parts.password:
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
        return parts._replace(netloc=f"{host}{port}").geturl()
    return url


def check_clone_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("https", "file"):
        raise SourceRefused("bad_url", f"only https and file URLs are cloned, got "
                                       f"{parts.scheme or 'none'!r}")
    if parts.username or parts.password:
        raise SourceRefused("bad_url", "credentials in the URL are not accepted; "
                                       "use GITHUB_TOKEN")
    if parts.scheme == "https" and not parts.hostname:
        raise SourceRefused("bad_url", "URL has no host")


def git_auth_env(url: str, token: str | None) -> dict[str, str]:
    """Environment that makes git send the token as an HTTP header (github.com only)."""
    host = (urlsplit(url).hostname or "").lower()
    if not token or host not in _TOKEN_HOSTS:
        return {}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}


def _git_env(extra: dict[str, str]) -> dict[str, str]:
    keep = ("PATH", "SYSTEMROOT", "SystemRoot", "TEMP", "TMP", "HOME", "USERPROFILE",
            "COMSPEC", "PATHEXT", "LANG", "LC_ALL")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": "",
                "GCM_INTERACTIVE": "never", "GIT_LFS_SKIP_SMUDGE": "1"})
    env.update(extra)
    return env


def _run_git(args: list[str], *, cwd: Path | None, env: dict[str, str],
             secrets: list[str], timeout_s: float = GIT_TIMEOUT_S) -> str:
    try:
        result = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True,
                                text=True, timeout=timeout_s, check=False)
    except FileNotFoundError as exc:
        raise SourceError("git is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise SourceError(f"git {args[0]} timed out after {timeout_s:.0f}s") from exc
    if result.returncode != 0:
        tail = "\n".join((result.stderr or result.stdout).strip().splitlines()[-5:])
        raise SourceError(f"git {args[0]} failed: {_scrub(tail, secrets)}")
    return result.stdout.strip()


def clone_github(url: str, branch: str | None, dest: Path, *, limits: Limits,
                 token: str | None = None, timeout_s: float = GIT_TIMEOUT_S) -> SourceResult:
    """`git clone --depth 1 [--branch b]` into `dest` and record the commit SHA."""
    check_clone_url(url)
    if branch is not None and not _BRANCH_RE.match(branch):
        raise SourceRefused("bad_branch", "branch name has invalid characters")
    if token is None:
        from factory.core.settings import get_settings

        secret = get_settings().github_token
        token = secret.get_secret_value() if secret else None
    secrets = [token] if token else []
    env = _git_env(git_auth_env(url, token))
    clear_dir(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    args = ["-c", "core.symlinks=false", "-c", "credential.helper=", "-c",
            "core.hooksPath=", "clone", "--depth", "1", "--single-branch",
            "--no-recurse-submodules", "--quiet"]
    if branch:
        args += ["--branch", branch]
    args += ["--", url, str(dest)]
    log.info("cloning %s branch=%s", safe_url(url), branch or "(default)")
    try:
        _run_git(args, cwd=None, env=env, secrets=secrets, timeout_s=timeout_s)
        sha = _run_git(["rev-parse", "HEAD"], cwd=dest, env=_git_env({}), secrets=secrets)
        entries = list(walk(dest, skip_dirs={".git"}, skip_env=False))
        check_limits(entries, limits)
    except BaseException:
        clear_dir(dest)
        raise
    if not _SHA_RE.match(sha):
        raise SourceError("git returned an unexpected commit id")
    return SourceResult(dest, sha, len(entries), sum(e.size for e in entries))


# ---- local folder ------------------------------------------------------------------


def read_head_sha(folder: Path) -> str | None:
    """The commit SHA of a local repository's HEAD, read from files (git is not run)."""
    git_dir = folder / ".git"
    if not git_dir.is_dir() or is_link(git_dir):
        return None
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if _SHA_RE.match(head):
        return head
    if not head.startswith("ref: "):
        return None
    ref = head[5:].strip()
    if ".." in ref.split("/"):
        return None
    try:
        sha = (git_dir / ref).read_text(encoding="utf-8").strip()
        return sha if _SHA_RE.match(sha) else None
    except OSError:
        pass
    try:
        for line in (git_dir / "packed-refs").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == ref and _SHA_RE.match(parts[0]):
                return parts[0]
    except OSError:
        return None
    return None


def _factory_dirs() -> list[Path]:
    from factory.core.settings import get_settings

    settings = get_settings()
    return [Path(settings.factory_workspaces_dir), Path(settings.factory_data_dir)]


def local_entries(source: Path, limits: Limits, *, exclude: list[Path] | None = None
                  ) -> list[FileEntry]:
    """Files a local copy would include (exclusions and the per-file size limit). The
    factory's own workspaces and data folders are never entered."""
    return list(walk(source, skip_dirs=EXCLUDED_DIRS, skip_env=True,
                     max_file_bytes=int(limits.max_file_kb * 1024),
                     exclude=[*_factory_dirs(), *(exclude or [])]))


def check_local_source(path: str | Path, allowed_roots: list[Path] | None = None) -> Path:
    source = Path(path)
    if not source.is_dir():
        raise SourceRefused("not_found", "local source folder does not exist")
    if not is_allowed_source(source, allowed_roots):
        raise SourceRefused("not_allowed", "folder is outside FACTORY_ALLOWED_ROOTS")
    return source.resolve()


def copy_local(path: str | Path, dest: Path, *, limits: Limits,
               allowed_roots: list[Path] | None = None) -> SourceResult:
    """Copy an allowed local folder into `dest`, skipping excluded folders, `.env*`
    files, links and files over `limits.max_file_kb`. The source is only read."""
    source = check_local_source(path, allowed_roots)
    entries = local_entries(source, limits, exclude=[dest])
    check_limits(entries, limits)
    clear_dir(dest)
    dest.mkdir(parents=True)
    try:
        for entry in entries:
            target = dest / entry.relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(long_path(source / entry.relative), long_path(target))
    except OSError as exc:
        clear_dir(dest)
        raise SourceError(f"copy failed: {type(exc).__name__}") from exc
    return SourceResult(dest, read_head_sha(source), len(entries),
                        sum(e.size for e in entries))


# ---- new project -------------------------------------------------------------------


def init_new(dest: Path, template: Path = TEMPLATE_DIR) -> SourceResult:
    """Copy the new-project template into `dest`."""
    clear_dir(dest)
    shutil.copytree(template, dest, ignore=shutil.ignore_patterns(
        "__pycache__", ".pytest_cache", "data"))
    entries = list(walk(dest, skip_env=False))
    return SourceResult(dest, None, len(entries), sum(e.size for e in entries))


# ---- workspace copies --------------------------------------------------------------


def copy_workspace(src: Path, dst: Path, *, skip: frozenset[str] = HEAVY_DIRS) -> Path:
    """Copy a workspace (base to run, run to task). Heavy folders such as
    `node_modules`, `.venv` and `.factory` are skipped; the install step restores them.
    Links are copied as links, never followed."""
    if dst.exists():
        raise SourceError("workspace copy destination already exists")
    shutil.copytree(long_path(src), long_path(dst), symlinks=True,
                    ignore=shutil.ignore_patterns(*sorted(skip)))
    return dst
