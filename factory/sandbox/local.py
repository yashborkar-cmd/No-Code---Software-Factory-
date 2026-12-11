"""`LocalSandbox`: the in-process `SandboxClient` (tests, single-process development, and
the implementation behind the broker service).

Docker first; when Docker is unavailable and the host has the profile's toolchain, the
subprocess fallback runs the same commands with `isolation="subprocess"` in the report.
If neither is possible, `SandboxUnavailable`.

Commands always come from the registry's language profile, never from the command
strings in `ProjectProfile`.
"""

from __future__ import annotations

import logging
import shutil
import time
import uuid
from pathlib import Path

from factory.core.errors import ConfigError, PathViolation, SandboxError, SandboxUnavailable
from factory.core.interfaces import PreviewHandle
from factory.core.policy import Policy, load_policy
from factory.sandbox.broker import DockerBroker
from factory.sandbox.install import Installer
from factory.sandbox.ladder import ORDER, Ladder, step_failure
from factory.sandbox.profiles import LanguageProfile, LanguageRegistry
from factory.sandbox.runners.base import Runner
from factory.sandbox.runners.docker_runner import DockerRunner
from factory.sandbox.runners.subprocess_runner import SubprocessRunner
from factory.schemas.common import ValidationLevel
from factory.schemas.project import ProjectProfile
from factory.schemas.reports import TestReport
from factory.schemas.specs import Endpoint

log = logging.getLogger(__name__)

DOCKER_CHECK_TTL_S = 30.0


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


class LocalSandbox:
    def __init__(self, *, policy: Policy | None = None, config_dir: Path | None = None,
                 registry: LanguageRegistry | None = None,
                 broker: DockerBroker | None = None,
                 docker_runner: DockerRunner | None = None,
                 subprocess_runner: SubprocessRunner | None = None,
                 workspaces_root: Path | None = None, out_root: Path | None = None,
                 use_docker: bool = True, allow_host_install: bool = False,
                 previews: object | None = None) -> None:
        from factory.core.settings import get_settings

        settings = get_settings()
        config_dir = Path(config_dir or settings.factory_config_dir)
        self.policy = policy or load_policy(config_dir / "policy.yaml")
        self.registry = registry or LanguageRegistry(config_dir, self.policy.features)
        self.broker = broker or DockerBroker()
        self.docker_runner = docker_runner or DockerRunner(self.broker)
        self.subprocess_runner = subprocess_runner or SubprocessRunner()
        self.workspaces_root = Path(workspaces_root) if workspaces_root else None
        self.out_root = Path(out_root or settings.factory_data_dir / "sandbox" / "out")
        self.use_docker = use_docker
        self.allow_host_install = allow_host_install
        self.previews = previews
        self._docker_ok: tuple[float, bool] | None = None

    # -- choosing a backend -----------------------------------------------------------

    def docker_available(self) -> bool:
        if not self.use_docker:
            return False
        now = time.monotonic()
        if self._docker_ok is None or now - self._docker_ok[0] > DOCKER_CHECK_TTL_S:
            self._docker_ok = (now, self.docker_runner.available())
        return self._docker_ok[1]

    def _subprocess_or_raise(self, language: LanguageProfile, why: str) -> Runner:
        if self.subprocess_runner.available(language.host_tools):
            log.warning("sandbox: reduced isolation (subprocess fallback)",
                        extra={"fields": {"reason": why, "profile": language.id}})
            return self.subprocess_runner
        raise SandboxUnavailable(
            f"{why}, and the host lacks the {language.id} toolchain "
            f"({', '.join(language.host_tools) or 'none listed'})")

    def runner_for(self, language: LanguageProfile) -> Runner:
        if self.docker_available():
            return self.docker_runner
        return self._subprocess_or_raise(language, "Docker is unavailable")

    def language(self, profile: ProjectProfile) -> LanguageProfile:
        try:
            return self.registry.get(profile.language.value)
        except ConfigError as exc:
            raise SandboxError(
                f"no enabled language profile for {profile.language.value!r}: "
                "analysis-only project") from exc

    def _check_workspace(self, workspace: Path) -> Path:
        workspace = Path(workspace)
        if not workspace.is_dir():
            raise SandboxError(f"workspace not found: {workspace}")
        if self.workspaces_root and not _within(workspace, self.workspaces_root):
            raise PathViolation("workspace is outside the workspaces root")
        return workspace.resolve()

    # -- SandboxClient ----------------------------------------------------------------

    def run_checks(self, workspace: Path, profile: ProjectProfile,
                   levels: list[ValidationLevel], test_ids: list[str] | None = None, *,
                   criteria_ids: list[str] | None = None, run_id: str | None = None,
                   ticket_key: str | None = None) -> TestReport:
        workspace = self._check_workspace(workspace)
        language = self.language(profile)
        runner = self.runner_for(language)
        try:
            return self._run(runner, workspace, profile, language, levels, test_ids,
                             criteria_ids, run_id, ticket_key)
        except SandboxUnavailable as exc:
            if runner is not self.docker_runner:
                raise
            self._docker_ok = (time.monotonic(), False)
            fallback = self._subprocess_or_raise(language, f"Docker failed: {exc}")
            return self._run(fallback, workspace, profile, language, levels, test_ids,
                             criteria_ids, run_id, ticket_key)

    def _run(self, runner: Runner, workspace: Path, profile: ProjectProfile,
             language: LanguageProfile, levels: list[ValidationLevel],
             test_ids: list[str] | None, criteria_ids: list[str] | None,
             run_id: str | None, ticket_key: str | None) -> TestReport:
        labels = {"factory.project": profile.project_id, "factory.run": run_id or "adhoc",
                  "factory.ticket": ticket_key or ""}
        out_dir = self.out_root / uuid.uuid4().hex
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            installer = Installer(runner, self.policy.timeouts,
                                  allow_host_install=self.allow_host_install)
            installed = installer.install(workspace, language, out_dir,
                                          project_id=profile.project_id, labels=labels)
            if not installed.ok:
                first = next((lvl for lvl in ORDER if lvl in set(levels)),
                             ValidationLevel.compile)
                failure = step_failure("install", installed.output,
                                       "dependency install failed")
                return TestReport(passed=0, failed=0, errors=1, skipped=0,
                                  duration_s=installed.duration_s, failures=[failure],
                                  level_reached=first, criteria_coverage={},
                                  isolation=runner.isolation,
                                  install_network=installed.network)
            report = Ladder(runner, self.policy.timeouts).run(
                workspace, language, levels, out_dir, test_ids=test_ids,
                criteria_ids=criteria_ids, labels=labels)
            return report.model_copy(update={
                "install_network": installed.network,
                "duration_s": round(report.duration_s + installed.duration_s, 3)})
        finally:
            shutil.rmtree(out_dir, ignore_errors=True)

    def _preview_manager(self):
        if self.previews is None:
            from factory.sandbox.preview import PreviewManager

            self.previews = PreviewManager(self.broker, self.registry, self.policy)
        return self.previews

    def start_preview(self, workspace: Path, profile: ProjectProfile,
                      run_id: str) -> PreviewHandle:
        workspace = self._check_workspace(workspace)
        if not self.docker_available():
            raise SandboxUnavailable("previews need Docker")
        return self._preview_manager().start(workspace, profile, run_id,
                                             self.language(profile))

    def stop_preview(self, preview_id: str) -> None:
        self._preview_manager().stop(preview_id)

    def run_smoke(self, handle: PreviewHandle, endpoints: list[Endpoint]) -> TestReport:
        from factory.sandbox.smoke import run_smoke

        return run_smoke(handle, endpoints)
