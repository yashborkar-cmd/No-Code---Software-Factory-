"""Docker runner: each command in a fresh, locked-down container.

Test and check steps: no network, read-only root with a tmpfs `/tmp`, non-root user, all
capabilities dropped, `no-new-privileges`, memory, CPU and process limits, the workspace at
`/work` and the output folder at `/out`. The install step (T02-10) differs only where it
must: a writable root, the package cache volume, and the allowlist proxy network (or the
open bridge network when there is no proxy, with install scripts disabled).

A run killed for memory, process count or time, or one that writes outside `/work` and
`/out`, raises `SandboxViolation`.
"""

from __future__ import annotations

import contextlib
import logging
import re
import threading
import time
from pathlib import Path

from factory.core.errors import SandboxError, SandboxViolation
from factory.sandbox.broker import ContainerConfig, DockerBroker
from factory.sandbox.commands import Target
from factory.sandbox.runners.base import Network, OutputTail, RunResult, RunSpec

log = logging.getLogger(__name__)

PROXY_NETWORK = "factory-egress"
DEFAULT_PROXY_URL = "http://egress-proxy:3128"


def proxy_env() -> dict[str, str]:
    """Environment that sends an install step through the egress proxy (the only way out of
    the internal `factory-egress` network). `FACTORY_EGRESS_PROXY` overrides the address."""
    import os

    url = os.environ.get("FACTORY_EGRESS_PROXY") or DEFAULT_PROXY_URL
    return {"HTTP_PROXY": url, "HTTPS_PROXY": url, "http_proxy": url, "https_proxy": url,
            "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1"}
_FORK_FAILURE = re.compile(r"fork: (?:retry: )?Resource temporarily unavailable|"
                           r"[Cc]an(?:'|no)t fork|BlockingIOError: \[Errno 11\]")
_READ_ONLY = re.compile(r"Read-only file system")


class DockerRunner:
    isolation = "docker"

    def __init__(self, broker: DockerBroker | None = None, *, memory_mb: int = 1024,
                 cpus: float = 1.0, pids_limit: int = 256, user: str = "1000:1000",
                 proxy_network: str | None = PROXY_NETWORK, poll_s: float = 0.25,
                 pids_check_s: float = 2.0) -> None:
        self.broker = broker or DockerBroker()
        self.memory_mb = memory_mb
        self.nano_cpus = int(cpus * 1_000_000_000)
        self.pids_limit = pids_limit
        self.user = user
        self.proxy_network = proxy_network
        self.poll_s = poll_s
        self.pids_check_s = pids_check_s
        self.last_inspect: dict | None = None   # container config of the last run (tests)

    def available(self) -> bool:
        return self.broker.available()

    def target(self, workspace: Path, out_dir: Path) -> Target:
        return Target(work="/work", out="/out", pathsep=":", shell="sh")

    def install_network(self) -> Network:
        """The network the install step gets: the allowlist proxy if it exists, else open."""
        if self.proxy_network and self.broker.network_exists(self.proxy_network):
            return "proxy"
        return "open"

    def _config(self, spec: RunSpec, workspace: Path, out_dir: Path) -> tuple[ContainerConfig,
                                                                               Network]:
        if not spec.image:
            raise SandboxError("Docker runner needs an image")
        labels = {"factory.kind": "install" if spec.install else "test", **spec.labels}
        env = {"HOME": "/tmp", **spec.env}
        volumes = {spec.cache_volume: spec.cache_dir} if spec.cache_volume and spec.cache_dir \
            else {}
        config = ContainerConfig(
            image=spec.image, command=["sh", "-c", spec.command], labels=labels,
            mounts={str(workspace): "/work", str(out_dir): "/out"}, volumes=volumes, env=env,
            working_dir="/work", network="none", user=self.user, read_only=True,
            mem_limit_mb=self.memory_mb, nano_cpus=self.nano_cpus, pids_limit=self.pids_limit)
        network: Network = "none"
        if spec.install:
            # Package managers need a writable root and their cache; they run as root so
            # the cache volume is writable. Install scripts are disabled by the profile.
            network = self.install_network() if spec.network != "none" else "none"
            config.network = {"proxy": self.proxy_network or "none", "open": "bridge",
                              "none": "none"}[network]
            config.read_only = False
            config.user = None
            config.cap_add = ["CHOWN", "DAC_OVERRIDE", "FOWNER", "SETUID", "SETGID"]
            if self.user:
                # Hand what the install wrote back to the test user (matters on Linux hosts).
                config.command = ["sh", "-c", f"({spec.command}); rc=$?; "
                                  f"chown -R {self.user} /work /out 2>/dev/null; exit $rc"]
            config.env = {**env, "HOME": "/root"}
            if network == "proxy":
                config.env.update(proxy_env())
        return config, network

    def run(self, spec: RunSpec, workspace: Path, out_dir: Path) -> RunResult:
        workspace = Path(workspace).resolve()
        out_dir = Path(out_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            # the broker may run as root while the test container runs as another user
            out_dir.chmod(0o777)
        config, network = self._config(spec, workspace, out_dir)
        started = time.monotonic()
        if spec.cache_volume:
            self.broker.ensure_volume(spec.cache_volume, {
                "factory.kind": "cache",
                **{k: v for k, v in spec.labels.items() if k == "factory.project"}})
        container_id = self.broker.start(config)
        tail = OutputTail()
        tail.last_output = started
        reader = threading.Thread(target=self._pump, args=(container_id, tail), daemon=True)
        reader.start()
        try:
            self.last_inspect = self.broker.inspect(container_id)
            violation = self._watch(container_id, spec, tail, started)
            reader.join(timeout=5)
            output = tail.text()
            _status, code, oom = self.broker.status(container_id)
            if violation is None:
                violation = self._after(code, oom, output)
            if violation:
                raise SandboxViolation(violation)
            return RunResult(exit_code=code if code is not None else -1, output=output,
                             duration_s=round(time.monotonic() - started, 3), network=network)
        finally:
            self.broker.remove(container_id)

    def _pump(self, container_id: str, tail: OutputTail) -> None:
        try:
            for chunk in self.broker.logs(container_id, follow=True):
                tail.add(chunk)
        except Exception as exc:  # the container may vanish when killed; logged, not fatal
            log.debug("log stream ended", extra={"fields": {"error": type(exc).__name__}})

    def _watch(self, container_id: str, spec: RunSpec, tail: OutputTail,
               started: float) -> str | None:
        next_pids = started + self.pids_check_s
        while True:
            status, _, _ = self.broker.status(container_id)
            if status not in {"created", "running", "restarting"}:
                return None
            now = time.monotonic()
            reason = None
            if now - started > spec.total_timeout_s:
                reason = f"time limit of {spec.total_timeout_s:g}s exceeded"
            elif now - tail.last_output > spec.stall_timeout_s:
                reason = f"no output for {spec.stall_timeout_s:g}s (stalled)"
            elif _FORK_FAILURE.search(tail.text()[-4000:]):
                reason = f"process limit of {self.pids_limit} reached"
            elif now >= next_pids:
                next_pids = now + self.pids_check_s
                current = self.broker.pids(container_id)
                if current is not None and current >= self.pids_limit - 2:
                    reason = f"process limit of {self.pids_limit} reached"
            if reason:
                self.broker.kill(container_id)
                return reason
            time.sleep(self.poll_s)

    def _after(self, code: int | None, oom: bool, output: str) -> str | None:
        if oom:
            return f"memory limit of {self.memory_mb} MB exceeded (OOM-killed)"
        if code == 137:
            return f"killed by the kernel (memory limit of {self.memory_mb} MB)"
        if _FORK_FAILURE.search(output[-4000:]):
            return f"process limit of {self.pids_limit} reached"
        if _READ_ONLY.search(output):
            return "tried to write outside /work and /out (read-only file system)"
        return None
