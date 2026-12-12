"""Local previews of generated apps (localhost only, with a TTL). Never production.

1. Use the project's `Dockerfile`, or generate one from the language profile.
2. Build on the allowlist proxy network when it exists (else the default network).
3. Run on the `factory-preview` network (a bridge without outbound NAT, so the app cannot
   reach out), publish the app port on `127.0.0.1:<random>`, same limits as tests,
   labels `factory.kind=preview`.
4. Poll the health paths until 2xx or 60 s; on failure collect the last 100 log lines and
   raise `SandboxError`.
5. `expires_at = now + preview_ttl_s`, kept as a container label. At most `max_previews`
   alive; the oldest is stopped first.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from factory.core.errors import SandboxError
from factory.core.interfaces import PreviewHandle
from factory.core.paths import check_id
from factory.core.policy import Policy
from factory.core.redaction import redact
from factory.sandbox.broker import ContainerConfig, ContainerInfo, DockerBroker
from factory.sandbox.commands import CommandBuilder, Target, image_for
from factory.sandbox.profiles import LanguageProfile, LanguageRegistry
from factory.sandbox.runners.docker_runner import PROXY_NETWORK, proxy_env
from factory.sandbox.smoke import connect_base
from factory.schemas.project import ProjectProfile

log = logging.getLogger(__name__)

PREVIEW_NETWORK = "factory-preview"
_NO_EGRESS = {"com.docker.network.bridge.enable_ip_masquerade": "false"}
_EXPOSE = re.compile(r"^\s*EXPOSE\s+(\d+)", re.IGNORECASE | re.MULTILINE)


@dataclass(frozen=True)
class DockerfilePlan:
    text: str
    port: int
    generated: bool


def plan_dockerfile(workspace: Path, language: LanguageProfile) -> DockerfilePlan:
    """The project's own Dockerfile, or one generated from the profile template."""
    own = workspace / "Dockerfile"
    if own.is_file():
        text = own.read_text(encoding="utf-8", errors="replace")
        match = _EXPOSE.search(text)
        return DockerfilePlan(text, int(match.group(1)) if match else language.default_port,
                              generated=False)
    if not language.dockerfile:
        raise SandboxError(f"profile {language.id} cannot generate a preview Dockerfile")
    port = language.default_port
    builder = CommandBuilder(language, workspace,
                             Target(work="/app", out="/tmp", pathsep=":", shell="sh"))
    start = builder.start(port)
    if not start:
        raise SandboxError("no start command for this project (preview impossible)")
    values = {
        "{image}": image_for(language, workspace),
        "{install}": builder.install() or "true",
        "{port_env}": language.port_env or "FACTORY_PORT",
        "{port}": str(port),
        "{start_exec}": json.dumps(["sh", "-c", start]),
    }
    text = language.dockerfile
    for key, value in values.items():
        text = text.replace(key, value)
    return DockerfilePlan(text, port, generated=True)


def _now() -> datetime:
    return datetime.now(UTC)


class PreviewManager:
    def __init__(self, broker: DockerBroker, registry: LanguageRegistry, policy: Policy, *,
                 health_timeout_s: float = 60, build_timeout_s: int = 900,
                 memory_mb: int = 1024, cpus: float = 1.0, pids_limit: int = 256) -> None:
        self.broker = broker
        self.registry = registry
        self.policy = policy
        self.health_timeout_s = health_timeout_s
        self.build_timeout_s = build_timeout_s
        self.memory_mb = memory_mb
        self.nano_cpus = int(cpus * 1_000_000_000)
        self.pids_limit = pids_limit

    # -- listing ----------------------------------------------------------------------

    def alive(self) -> list[ContainerInfo]:
        return [c for c in self.broker.list(kind="preview")
                if c.status in {"created", "running", "restarting"}]

    def expired(self, now: datetime | None = None) -> list[ContainerInfo]:
        moment = (now or _now()).timestamp()
        result = []
        for container in self.broker.list(kind="preview"):
            try:
                expires = float(container.labels.get("factory.expires_at", "0"))
            except ValueError:
                expires = 0.0
            if expires <= moment:
                result.append(container)
        return result

    def _make_room(self) -> None:
        alive = sorted(self.alive(), key=lambda c: c.labels.get("factory.created_at", ""))
        while len(alive) >= self.policy.concurrency.max_previews:
            oldest = alive.pop(0)
            log.info("preview limit reached; stopping the oldest",
                     extra={"fields": {"preview": oldest.labels.get("factory.preview_id")}})
            self.stop(oldest.labels.get("factory.preview_id", ""), container_id=oldest.id)

    # -- start and stop ---------------------------------------------------------------

    def start(self, workspace: Path, profile: ProjectProfile, run_id: str,
              language: LanguageProfile | None = None) -> PreviewHandle:
        check_id(run_id, "run id")
        language = language or self.registry.get(profile.language.value)
        plan = plan_dockerfile(Path(workspace), language)
        preview_id = f"pv-{uuid.uuid4().hex[:12]}"
        tag = f"factory-preview-{preview_id}"
        base = {"factory.run": run_id, "factory.project": profile.project_id,
                "factory.preview_id": preview_id}
        build_network = PROXY_NETWORK if self.broker.network_exists(PROXY_NETWORK) else None
        self.broker.build_image(Path(workspace), plan.text, tag,
                                {"factory.kind": "preview-image", **base},
                                network=build_network, timeout_s=self.build_timeout_s,
                                buildargs=proxy_env() if build_network else None)
        self._make_room()
        self.broker.ensure_network(PREVIEW_NETWORK, {"factory.kind": "network"}, _NO_EGRESS)
        created = _now()
        expires = created + timedelta(seconds=self.policy.timeouts.preview_ttl_s)
        port_key = f"{plan.port}/tcp"
        config = ContainerConfig(
            image=tag, command=None, working_dir=None, network=PREVIEW_NETWORK, user=None,
            read_only=False, mem_limit_mb=self.memory_mb, nano_cpus=self.nano_cpus,
            pids_limit=self.pids_limit, ports={port_key: ("127.0.0.1", None)},
            labels={"factory.kind": "preview", **base,
                    "factory.created_at": f"{created.timestamp():.3f}",
                    "factory.expires_at": f"{expires.timestamp():.3f}",
                    "factory.build_network": "proxy" if build_network else "open"})
        container_id = self.broker.start(config)
        try:
            host_port = self.broker.published_port(container_id, port_key)
            if host_port is None:
                raise SandboxError("preview port was not published")
            url = f"http://127.0.0.1:{host_port}"
            self._wait_healthy(container_id, url, language.health_paths)
        except Exception:
            self.stop(preview_id, container_id=container_id)
            raise
        return PreviewHandle(id=preview_id, url=url, container_id=container_id,
                             expires_at=expires)

    def _wait_healthy(self, container_id: str, url: str, paths: list[str]) -> None:
        url = connect_base(url)          # inside the compose broker, 127.0.0.1 is not the host
        deadline = time.monotonic() + self.health_timeout_s
        with httpx.Client(timeout=2.0, follow_redirects=False, trust_env=False) as client:
            while time.monotonic() < deadline:
                status, _, _ = self.broker.status(container_id)
                if status not in {"created", "running", "restarting"}:
                    break
                for path in paths:
                    try:
                        if client.get(url + path).is_success:
                            return
                    except httpx.HTTPError:
                        pass
                time.sleep(0.5)
        raw = self.broker.logs(container_id, follow=False, tail=100)
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else ""
        raise SandboxError("preview failed its health check; last log lines:\n"
                           + redact(text, "file").text)

    def stop(self, preview_id: str, container_id: str | None = None) -> None:
        """Stop and remove a preview and its image. Unknown ids are ignored."""
        if not preview_id.startswith("pv-") or not check_id(preview_id, "preview id"):
            raise SandboxError(f"invalid preview id: {preview_id!r}")
        ids = {c.id for c in self.broker.list(labels={"factory.preview_id": preview_id},
                                              kind="preview")}
        if container_id:
            ids.add(container_id)
        for cid in ids:
            self.broker.remove(cid)
        self.broker.remove_image(f"factory-preview-{preview_id}")

    def stop_expired(self, now: datetime | None = None) -> list[str]:
        stopped = []
        for container in self.expired(now):
            preview_id = container.labels.get("factory.preview_id", "")
            if preview_id.startswith("pv-"):
                self.stop(preview_id, container_id=container.id)
                stopped.append(preview_id)
            else:
                self.broker.remove(container.id)
        return stopped
