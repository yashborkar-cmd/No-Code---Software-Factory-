"""Dependency install step, before any test run.

Runs the profile's install command in its own container step with the per-project package
cache volume, on the allowlist proxy network when it exists and otherwise on the open
bridge network (install scripts are always disabled by the profile). The result is cached
by the hash of the lockfile, the install command and the image: a marker in
`<workspace>/.factory/` records it, so copies of an installed workspace skip the step.

The subprocess fallback does not install on the host unless explicitly allowed: running
a project's dependency installer outside a container is not something we do by default.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

from factory.core.policy import Timeouts
from factory.core.redaction import redact
from factory.sandbox.commands import CommandBuilder, choose_package_manager, image_for
from factory.sandbox.profiles import LanguageProfile
from factory.sandbox.runners.base import Network, Runner, RunSpec

log = logging.getLogger(__name__)

MARKER_DIR = ".factory"


@dataclass(frozen=True)
class InstallResult:
    ran: bool                       # the install command ran in this call
    cached: bool                    # skipped because the same install already succeeded
    ok: bool
    network: Network | None         # None: no install needed
    output: str = ""
    duration_s: float = 0.0


def install_key(profile: LanguageProfile, workspace: Path, command: str) -> str:
    """Hash of the lockfile and manifests (every file the profile's detection names, such
    as `requirements.txt`, `package.json`, `pom.xml`, `*.csproj`), the install command and
    the image."""
    pm = choose_package_manager(profile, workspace)
    names = {pm.lockfile} if pm and pm.lockfile else set()
    names.update(profile.detect.files_any)
    files = {workspace / name for name in names if (workspace / name).is_file()}
    for pattern in profile.detect.globs_any:
        if pattern.endswith(".py"):
            continue                    # source files are not manifests
        files.update(p for p in workspace.glob(pattern) if p.is_file())
        files.update(p for p in workspace.glob(f"*/{pattern}") if p.is_file())
    digest = hashlib.sha256()
    digest.update(command.encode())
    digest.update(image_for(profile, workspace).encode())
    for path in sorted(files):
        digest.update(path.relative_to(workspace).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def cache_volume_name(project_id: str, profile_id: str) -> str:
    return f"factory-cache-{project_id}-{profile_id}"


class Installer:
    def __init__(self, runner: Runner, timeouts: Timeouts | None = None, *,
                 allow_host_install: bool = False) -> None:
        self.runner = runner
        self.timeouts = timeouts or Timeouts()
        self.allow_host_install = allow_host_install

    def install(self, workspace: Path, profile: LanguageProfile, out_dir: Path, *,
                project_id: str = "default", labels: dict[str, str] | None = None
                ) -> InstallResult:
        workspace = Path(workspace)
        builder = CommandBuilder(profile, workspace, self.runner.target(workspace, out_dir))
        command = builder.install()
        if command is None:
            return InstallResult(ran=False, cached=False, ok=True, network=None)
        if self.runner.isolation == "subprocess" and not self.allow_host_install:
            log.warning("subprocess fallback: dependency install skipped on the host",
                        extra={"fields": {"profile": profile.id}})
            return InstallResult(ran=False, cached=False, ok=True, network=None)
        marker = workspace / MARKER_DIR / f"install-{install_key(profile, workspace, command)}.ok"
        if marker.is_file():
            recorded = marker.read_text(encoding="utf-8").strip()
            network: Network = recorded if recorded in {"none", "proxy", "open"} else "open"
            return InstallResult(ran=False, cached=True, ok=True, network=network)
        spec = RunSpec(
            command=command, env=builder.env(), image=image_for(profile, workspace),
            network="proxy", install=True,
            cache_volume=cache_volume_name(project_id, profile.id) if profile.cache_dir
            else None,
            cache_dir=profile.cache_dir, total_timeout_s=self.timeouts.sandbox_total_s,
            stall_timeout_s=self.timeouts.sandbox_stall_s,
            labels={"factory.project": project_id, **(labels or {})}, tools=profile.host_tools)
        result = self.runner.run(spec, workspace, out_dir)
        ok = result.exit_code == 0
        if ok:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(result.network + "\n", encoding="utf-8", newline="\n")
        return InstallResult(ran=True, cached=False, ok=ok, network=result.network,
                             output=redact(result.output, "file").text,
                             duration_s=result.duration_s)
