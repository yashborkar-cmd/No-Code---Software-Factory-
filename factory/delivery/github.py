"""GitHub branch push and pull request (flag `features.github_pr`).

- The commit is built with plumbing on the project's cloned repository (`base/.git`) and a
  temporary index: no checkout, no working tree, nothing but the run's changed files on top
  of the cloned commit.
- Branch `factory/<epic-key-lowercase>`, with a numeric suffix when the name is taken. Only a
  plain push of a new branch: never the default branch, never `--force`, never a delete.
- The token is sent as an HTTP header, never in a URL, and is scrubbed from every message.
- The PR goes through the REST API (`POST /repos/{owner}/{repo}/pulls`) with httpx; the base
  URL and transport are configurable for tests and GitHub Enterprise.
"""

from __future__ import annotations

import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from factory.delivery.errors import DeliveryError
from factory.delivery.gitcmd import IDENTITY, auth_env, git, scrub

log = logging.getLogger(__name__)

API_BASE = "https://api.github.com"
NULL_SHA = "0" * 40
_SLUG = re.compile(r"^[A-Za-z0-9_.-]+$")
_BRANCH_PART = re.compile(r"[^a-z0-9._-]+")


@dataclass(frozen=True)
class GithubConfig:
    token: str | None = None
    api_base: str = API_BASE
    enterprise_host: str | None = None
    repo: tuple[str, str] | None = None            # (owner, name) when not in the project URL
    transport: httpx.BaseTransport | None = None   # tests: httpx.MockTransport
    timeout_s: float = 30.0

    @property
    def secrets(self) -> list[str]:
        return [self.token] if self.token else []


def config_from_settings(**override) -> GithubConfig:
    """Token from `GITHUB_TOKEN`, API base from `GITHUB_API_URL` (Enterprise), optional."""
    import os

    from factory.core.settings import get_settings

    secret = get_settings().github_token
    api = os.environ.get("GITHUB_API_URL")
    values = {"token": secret.get_secret_value() if secret else None}
    if api:
        values["api_base"] = api.rstrip("/")
        host = urlsplit(api).hostname
        if host and host != "api.github.com":
            values["enterprise_host"] = host
    values.update(override)
    return GithubConfig(**values)


def parse_repo(url: str, enterprise_host: str | None = None) -> tuple[str, str]:
    """(owner, repo) of `https://github.com/<owner>/<repo>[.git]`. Any other host is refused
    unless it is the configured Enterprise host."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    allowed = {"github.com", "www.github.com"} | ({enterprise_host.lower()}
                                                  if enterprise_host else set())
    if parts.scheme != "https" or host not in allowed:
        raise DeliveryError("pull requests are opened only for https://github.com/<owner>/"
                            "<repo> projects (or the configured GitHub Enterprise host)")
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) != 2:
        raise DeliveryError("the project URL must be https://<host>/<owner>/<repo>")
    owner, name = segments[0], segments[1].removesuffix(".git")
    if not (_SLUG.match(owner) and _SLUG.match(name)):
        raise DeliveryError("the project URL has an invalid owner or repository name")
    return owner, name


def branch_name(epic_key: str) -> str:
    slug = re.sub(r"\.{2,}", "-", _BRANCH_PART.sub("-", epic_key.lower())).strip("-.") or "run"
    slug = slug.removesuffix(".lock") or "run"
    return f"factory/{slug}"


def _remote_branches(remote: str, env: dict[str, str], secrets: list[str]) -> set[str]:
    out = git(["ls-remote", "--heads", remote], env=env, secrets=secrets)
    return {line.split("\t", 1)[1].removeprefix("refs/heads/")
            for line in out.splitlines() if "\t" in line}


def free_branch(remote: str, wanted: str, env: dict[str, str], secrets: list[str]) -> str:
    """`wanted`, or `wanted-2`, `wanted-3`, ... when the branch already exists."""
    taken = _remote_branches(remote, env, secrets)
    if wanted not in taken:
        return wanted
    number = 2
    while f"{wanted}-{number}" in taken:
        number += 1
    return f"{wanted}-{number}"


def default_branch(remote: str, env: dict[str, str], secrets: list[str],
                   fallback: str | None = None) -> str:
    try:
        out = git(["ls-remote", "--symref", remote, "HEAD"], env=env, secrets=secrets)
    except DeliveryError:
        out = ""
    for line in out.splitlines():
        if line.startswith("ref: refs/heads/"):
            return line.split("\t", 1)[0].removeprefix("ref: refs/heads/")
    return fallback or "main"


def build_commit(git_dir: Path, changes: dict[str, str | None], message: str) -> tuple[str, str]:
    """A commit with `changes` on top of the repository's HEAD, built with a temporary
    index. Returns (commit sha, parent sha). Deleted files have the content `None`."""
    parent = git(["rev-parse", "--verify", "HEAD^{commit}"], git_dir=git_dir)
    with tempfile.TemporaryDirectory(prefix="factory-index-") as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index"), **IDENTITY}
        git(["read-tree", parent], git_dir=git_dir, env=env)
        modes: dict[str, str] = {}
        for line in git(["ls-files", "-s", "-z"], git_dir=git_dir, env=env).split("\0"):
            meta, _, path = line.partition("\t")
            if path:
                modes[path] = meta.split()[0]
        entries = []
        for path, content in sorted(changes.items()):
            if content is None:
                entries.append(f"0 {NULL_SHA}\t{path}")
                continue
            blob = git(["hash-object", "-w", "--stdin"], git_dir=git_dir, env=env,
                       stdin=content.encode("utf-8"))
            entries.append(f"{modes.get(path, '100644')} {blob}\t{path}")
        git(["update-index", "-z", "--index-info"], git_dir=git_dir, env=env,
            stdin=("\0".join(entries) + "\0").encode("utf-8"))
        tree = git(["write-tree"], git_dir=git_dir, env=env)
        commit = git(["commit-tree", tree, "-p", parent, "-m", message], git_dir=git_dir,
                     env=env)
    return commit, parent


def push_new_branch(git_dir: Path, remote: str, commit: str, branch: str,
                    env: dict[str, str], secrets: list[str]) -> None:
    """Plain push of one new branch. The refspec has no `+` and never names a default or
    existing branch; git itself refuses anything that is not a fast-forward."""
    if not branch.startswith("factory/"):
        raise DeliveryError("only factory/ branches are pushed")
    git(["push", "--no-verify", remote, f"{commit}:refs/heads/{branch}"], git_dir=git_dir,
        env=env, secrets=secrets)


def open_pull_request(cfg: GithubConfig, owner: str, repo: str, *, head: str, base: str,
                      title: str, body: str, draft: bool) -> str:
    """Create the PR and return its URL."""
    url = f"{cfg.api_base.rstrip('/')}/repos/{owner}/{repo}/pulls"
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "ai-software-factory"}
    if cfg.token:
        headers["Authorization"] = f"Bearer {cfg.token}"
    payload = {"title": title, "head": head, "base": base, "body": body, "draft": draft}
    try:
        with httpx.Client(transport=cfg.transport, timeout=cfg.timeout_s) as client:
            response = client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise DeliveryError(f"GitHub API unreachable: {type(exc).__name__}") from exc
    if response.status_code not in (200, 201):
        detail = scrub(response.text[:200], cfg.secrets)
        raise DeliveryError(f"GitHub refused the pull request ({response.status_code}): "
                            f"{detail}")
    link = response.json().get("html_url")
    if not isinstance(link, str):
        raise DeliveryError("GitHub answered without a pull request URL")
    return link


@dataclass
class Published:
    branch: str
    commit: str
    pr_url: str | None = None


def publish_branch(git_dir: Path, remote: str, changes: dict[str, str | None], *,
                   epic_key: str, epic_title: str, cfg: GithubConfig) -> Published:
    """Commit `changes` and push them to a new `factory/<epic>` branch."""
    env = auth_env(remote, cfg.token, cfg.enterprise_host)
    branch = free_branch(remote, branch_name(epic_key), env, cfg.secrets)
    commit, _parent = build_commit(git_dir, changes, f"{epic_key}: {epic_title}")
    push_new_branch(git_dir, remote, commit, branch, env, cfg.secrets)
    log.info("pushed branch %s (%d files)", branch, len(changes))
    return Published(branch=branch, commit=commit)


__all__ = ["GithubConfig", "Published", "branch_name", "build_commit", "config_from_settings",
           "default_branch", "free_branch", "open_pull_request", "parse_repo",
           "publish_branch", "push_new_branch"]
