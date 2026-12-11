"""Running `git` safely: a clean environment, no prompts, no credential helpers, and every
error message scrubbed of the token and of anything the redactor recognises."""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from factory.core.redaction import redact
from factory.delivery.errors import DeliveryError

GIT_TIMEOUT_S = 120
TOKEN_HOSTS = {"github.com", "www.github.com"}
_KEEP = ("PATH", "SYSTEMROOT", "SystemRoot", "TEMP", "TMP", "HOME", "USERPROFILE", "COMSPEC",
         "PATHEXT", "LANG", "LC_ALL")
IDENTITY = {"GIT_AUTHOR_NAME": "AI Software Factory", "GIT_AUTHOR_EMAIL": "factory@localhost",
            "GIT_COMMITTER_NAME": "AI Software Factory",
            "GIT_COMMITTER_EMAIL": "factory@localhost"}


def auth_env(url: str, token: str | None, enterprise_host: str | None = None
             ) -> dict[str, str]:
    """Make git send the token as an HTTP header (never in the URL), for github.com and
    the configured enterprise host only."""
    host = (urlsplit(url).hostname or "").lower()
    allowed = TOKEN_HOSTS | ({enterprise_host.lower()} if enterprise_host else set())
    if not token or host not in allowed:
        return {}
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: os.environ[k] for k in _KEEP if k in os.environ}
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": "",
                "GCM_INTERACTIVE": "never", "GIT_LFS_SKIP_SMUDGE": "1"})
    env.update(extra or {})
    return env


def scrub(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return redact(text, "log").text


def git(args: list[str], *, cwd: Path | None = None, git_dir: Path | None = None,
        env: dict[str, str] | None = None, secrets: list[str] | None = None,
        stdin: bytes | None = None, timeout_s: float = GIT_TIMEOUT_S) -> str:
    """Run git and return stdout (stripped). Raises `DeliveryError` with a scrubbed message."""
    secrets = secrets or []
    command = ["git", "-c", "credential.helper=", "-c", "core.hooksPath=",
               *(["--git-dir", str(git_dir)] if git_dir else []), *args]
    try:
        result = subprocess.run(command, cwd=cwd, env=clean_env(env), input=stdin,
                                capture_output=True, timeout=timeout_s, check=False)
    except FileNotFoundError as exc:
        raise DeliveryError("git is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise DeliveryError(f"git {args[0]} timed out after {timeout_s:.0f}s") from exc
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise DeliveryError(f"git {args[0]} failed: "
                            f"{scrub(chr(10).join(tail.splitlines()[-4:]), secrets)}")
    return result.stdout.decode("utf-8", "replace").strip()


__all__ = ["IDENTITY", "auth_env", "clean_env", "git", "scrub"]
