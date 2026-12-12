"""The only module that talks to Docker.

`DockerBroker` wraps the Docker SDK: containers, images, networks and volumes, always with
`factory.*` labels. Everything else in the sandbox (runner, previews, reaper) goes through
it. Run as `python -m factory.sandbox.broker` it starts the HTTP sandbox service
(`factory.sandbox.service.app`), the one process in the compose stack that holds the
Docker socket.
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import tarfile
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory.core.errors import SandboxError, SandboxUnavailable

log = logging.getLogger(__name__)

LABEL_PREFIX = "factory."


@dataclass
class ContainerConfig:
    """Everything a sandbox container may be given. Defaults are the strict test settings."""

    image: str
    command: list[str] | None                                   # None: the image's CMD
    labels: dict[str, str]
    mounts: dict[str, str] = field(default_factory=dict)        # host path -> container path
    volumes: dict[str, str] = field(default_factory=dict)       # named volume -> path
    env: dict[str, str] = field(default_factory=dict)
    working_dir: str | None = "/work"                           # None: the image's
    network: str = "none"
    user: str | None = "1000:1000"
    read_only: bool = True
    tmpfs: dict[str, str] = field(default_factory=lambda: {"/tmp": "rw,exec,size=256m"})
    mem_limit_mb: int = 1024
    nano_cpus: int = 1_000_000_000
    pids_limit: int = 256
    cap_drop: list[str] = field(default_factory=lambda: ["ALL"])
    cap_add: list[str] = field(default_factory=list)
    security_opt: list[str] = field(default_factory=lambda: ["no-new-privileges"])
    ports: dict[str, tuple[str, int | None]] = field(default_factory=dict)


@dataclass(frozen=True)
class ContainerInfo:
    id: str
    labels: dict[str, str]
    status: str
    ports: dict[str, Any]


def parse_volume_map(text: str | None) -> dict[str, str]:
    """`FACTORY_VOLUME_MAP`: `/workspaces=factory-workspaces;/data=factory-data`. Inside a
    container, paths like `/workspaces/p1/runs/r1/main` are not host paths, so a sandbox
    container cannot bind-mount them. Mapped prefixes are mounted as the named volume with a
    `subpath` instead (Docker Engine 26 or newer)."""
    mapping: dict[str, str] = {}
    for item in (text or "").replace(",", ";").split(";"):
        prefix, _, volume = item.partition("=")
        if prefix.strip() and volume.strip():
            mapping[prefix.strip().rstrip("/") or "/"] = volume.strip()
    return mapping


def _check_labels(labels: dict[str, str]) -> None:
    if not labels.get("factory.kind"):
        raise SandboxError("every factory container needs a factory.kind label")
    for key in labels:
        if not key.startswith(LABEL_PREFIX):
            raise SandboxError(f"label outside the factory namespace: {key}")


class DockerBroker:
    """Thin, typed wrapper over the Docker SDK. Raises SandboxUnavailable when the daemon
    cannot be reached."""

    def __init__(self, client: Any | None = None, base_url: str | None = None,
                 timeout_s: int = 60, volume_map: dict[str, str] | None = None) -> None:
        self._client = client
        self.volume_map = (volume_map if volume_map is not None
                           else parse_volume_map(os.environ.get("FACTORY_VOLUME_MAP")))
        self._base_url = base_url
        self._timeout_s = timeout_s
        self._lock = threading.Lock()

    # -- connection -------------------------------------------------------------------

    @property
    def client(self) -> Any:
        with self._lock:
            if self._client is None:
                try:
                    import docker

                    if self._base_url:
                        self._client = docker.DockerClient(base_url=self._base_url,
                                                           timeout=self._timeout_s)
                    else:
                        self._client = docker.from_env(timeout=self._timeout_s)
                except Exception as exc:  # docker raises many types when the daemon is absent
                    raise SandboxUnavailable(f"Docker is not available: {exc}") from exc
            return self._client

    def _call(self, fn: Callable[[], Any]) -> Any:
        import docker.errors
        import requests.exceptions

        try:
            return fn()
        except (docker.errors.APIError, docker.errors.DockerException) as exc:
            if isinstance(exc, docker.errors.NotFound):
                raise
            if isinstance(exc, docker.errors.APIError):
                raise SandboxError(f"Docker error: {exc.explanation or exc}") from exc
            raise SandboxUnavailable(f"Docker is not available: {exc}") from exc
        except (requests.exceptions.ConnectionError, OSError) as exc:
            raise SandboxUnavailable(f"Docker is not available: {exc}") from exc

    def ping(self) -> bool:
        """True when the daemon answers; raises SandboxUnavailable otherwise."""
        return bool(self._call(lambda: self.client.ping()))

    def available(self) -> bool:
        try:
            return self.ping()
        except SandboxUnavailable:
            return False

    # -- images -----------------------------------------------------------------------

    def has_image(self, image: str) -> bool:
        import docker.errors

        try:
            self._call(lambda: self.client.images.get(image))
        except docker.errors.NotFound:
            return False
        return True

    def ensure_image(self, image: str) -> None:
        if not self.has_image(image):
            log.info("pulling sandbox image", extra={"fields": {"image": image}})
            self._call(lambda: self.client.images.pull(image))

    def build_image(self, context_dir: Path, dockerfile_text: str, tag: str,
                    labels: dict[str, str], network: str | None = None,
                    timeout_s: int = 600, buildargs: dict[str, str] | None = None
                    ) -> tuple[str, str]:
        """Build `tag` from `context_dir` with the given Dockerfile text. Returns
        (image id, build log tail). Raises SandboxError with the log tail on failure."""
        import docker.errors

        _check_labels(labels)
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as tar:
            for path in sorted(Path(context_dir).rglob("*")):
                rel = path.relative_to(context_dir)
                if rel.parts[0] in {".git", "node_modules", ".factory"} or path.is_symlink():
                    continue
                if path.is_file():
                    tar.add(path, arcname=rel.as_posix(), recursive=False)
            data = dockerfile_text.encode()
            info = tarfile.TarInfo("Dockerfile.factory")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        archive.seek(0)
        lines: list[str] = []
        try:
            image, logs = self.client.images.build(
                fileobj=archive, custom_context=True, dockerfile="Dockerfile.factory",
                tag=tag, labels=labels, rm=True, forcerm=True, network_mode=network,
                timeout=timeout_s, buildargs=buildargs)
            for entry in logs:
                if "stream" in entry:
                    lines.extend(entry["stream"].splitlines())
        except docker.errors.BuildError as exc:
            for entry in exc.build_log:
                if isinstance(entry, dict) and "stream" in entry:
                    lines.extend(entry["stream"].splitlines())
            raise SandboxError("image build failed:\n" + "\n".join(lines[-100:])) from exc
        except docker.errors.APIError as exc:
            raise SandboxError(f"image build failed: {exc.explanation or exc}") from exc
        return image.id, "\n".join(lines[-100:])

    def list_images(self, kind: str) -> list[str]:
        """Tags of images labelled `factory.kind=<kind>`."""
        images = self._call(lambda: self.client.images.list(
            filters={"label": f"factory.kind={kind}"}))
        return sorted({tag.split(":")[0] for image in images for tag in (image.tags or [])})

    def remove_image(self, tag: str) -> None:
        import docker.errors

        with contextlib.suppress(docker.errors.NotFound):
            self._call(lambda: self.client.images.remove(tag, force=True))

    # -- networks and volumes ---------------------------------------------------------

    def network_exists(self, name: str) -> bool:
        return bool(self._call(lambda: self.client.networks.list(names=[name])))

    def ensure_network(self, name: str, labels: dict[str, str],
                       options: dict[str, str] | None = None) -> None:
        if not self.network_exists(name):
            _check_labels(labels)
            self._call(lambda: self.client.networks.create(
                name, driver="bridge", labels=labels, options=options or {}))

    def ensure_volume(self, name: str, labels: dict[str, str]) -> None:
        import docker.errors

        try:
            self._call(lambda: self.client.volumes.get(name))
        except docker.errors.NotFound:
            _check_labels(labels)
            self._call(lambda: self.client.volumes.create(name, labels=labels))

    # -- containers -------------------------------------------------------------------

    def start(self, config: ContainerConfig) -> str:
        """Create and start a container; returns its id."""
        _check_labels(config.labels)
        volumes: dict[str, dict[str, str]] = {}
        volume_mounts = []
        for host, target in config.mounts.items():
            mapped = self._mapped_volume(host)
            if mapped is None:
                volumes[str(Path(host).resolve())] = {"bind": target, "mode": "rw"}
            else:
                from docker.types import Mount

                volume_mounts.append(Mount(target, mapped[0], type="volume", subpath=mapped[1]))
        volumes.update({name: {"bind": target, "mode": "rw"}
                        for name, target in config.volumes.items()})
        memory = f"{config.mem_limit_mb}m"
        kwargs: dict[str, Any] = {
            "command": config.command or None, "labels": config.labels, "volumes": volumes,
            "environment": config.env, "working_dir": config.working_dir,
            "network_mode": config.network if config.network in {"none", "bridge"} else None,
            "network": None if config.network in {"none", "bridge"} else config.network,
            "user": config.user, "read_only": config.read_only, "tmpfs": config.tmpfs,
            "mem_limit": memory, "memswap_limit": memory, "nano_cpus": config.nano_cpus,
            "pids_limit": config.pids_limit, "cap_drop": config.cap_drop,
            "cap_add": config.cap_add or None, "security_opt": config.security_opt,
            "mounts": volume_mounts or None,
            "ports": config.ports or None, "detach": True, "stdin_open": False, "tty": False,
        }
        kwargs = {k: v for k, v in kwargs.items() if v is not None}
        self.ensure_image(config.image)
        container = self._call(lambda: self.client.containers.run(config.image, **kwargs))
        return container.id

    def _mapped_volume(self, host: str) -> tuple[str, str | None] | None:
        """(named volume, subpath) when `host` lies under a mapped prefix, else None."""
        path = Path(host).as_posix()
        for prefix, volume in self.volume_map.items():
            if path == prefix or path.startswith(prefix.rstrip("/") + "/"):
                rel = path[len(prefix):].strip("/")
                if ".." in rel.split("/"):
                    raise SandboxError("mount path escapes its volume")
                return volume, rel or None
        return None

    def _container(self, container_id: str) -> Any:
        return self._call(lambda: self.client.containers.get(container_id))

    def inspect(self, container_id: str) -> dict[str, Any]:
        return self._container(container_id).attrs

    def status(self, container_id: str) -> tuple[str, int | None, bool]:
        """(status, exit code, OOM-killed)."""
        state = self.inspect(container_id)["State"]
        code = state.get("ExitCode") if state.get("Status") == "exited" else None
        return state.get("Status", "unknown"), code, bool(state.get("OOMKilled"))

    def logs(self, container_id: str, follow: bool = True, tail: int | str = "all"
             ) -> Iterator[bytes] | bytes:
        container = self._container(container_id)
        if follow:
            return container.logs(stream=True, follow=True, stdout=True, stderr=True)
        return container.logs(stream=False, stdout=True, stderr=True, tail=tail)

    def pids(self, container_id: str) -> int | None:
        try:
            stats = self._container(container_id).stats(stream=False, one_shot=True)
        except Exception:  # stats are best effort; the limit itself is enforced by Docker
            return None
        return (stats.get("pids_stats") or {}).get("current")

    def published_port(self, container_id: str, container_port: str) -> int | None:
        ports = self.inspect(container_id)["NetworkSettings"].get("Ports") or {}
        bindings = ports.get(container_port) or []
        for binding in bindings:
            if binding.get("HostPort"):
                return int(binding["HostPort"])
        return None

    def kill(self, container_id: str) -> None:
        import docker.errors

        with contextlib.suppress(docker.errors.NotFound, SandboxError):
            self._container(container_id).kill()

    def remove(self, container_id: str) -> None:
        """Force-remove a container. Idempotent: a container that is gone, or whose removal
        is already in progress elsewhere, counts as removed."""
        import docker.errors

        try:
            self._container(container_id).remove(force=True, v=True)
        except docker.errors.NotFound:
            pass
        except (docker.errors.APIError, SandboxError) as exc:
            if "already in progress" not in str(exc):
                raise

    def list(self, labels: dict[str, str] | None = None, kind: str | None = None
             ) -> list[ContainerInfo]:
        """Factory containers (any state), filtered by labels."""
        filters = [f"{k}={v}" for k, v in (labels or {}).items()]
        filters.append(f"factory.kind={kind}" if kind else "factory.kind")
        containers = self._call(lambda: self.client.containers.list(
            all=True, filters={"label": filters}))
        return [ContainerInfo(id=c.id, labels=dict(c.labels or {}), status=c.status,
                              ports=dict(c.ports or {})) for c in containers]


def main() -> None:  # pragma: no cover - process entry point
    from factory.sandbox.service.app import serve

    serve()


if __name__ == "__main__":  # pragma: no cover
    main()
