"""Runner protocol and the data it exchanges."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from factory.sandbox.commands import Target

Isolation = Literal["docker", "subprocess"]
Network = Literal["none", "proxy", "open"]
MAX_OUTPUT_BYTES = 256 * 1024


class RunSpec(BaseModel):
    """One command to run. `command` is always built by `commands.CommandBuilder`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command: str
    env: dict[str, str] = {}
    image: str | None = None                # Docker only
    network: Network = "none"               # only the install step may ask for more
    total_timeout_s: float = 600
    stall_timeout_s: float = 120
    labels: dict[str, str] = {}
    cache_volume: str | None = None         # Docker: named volume for the package cache
    cache_dir: str | None = None            # where the cache volume is mounted
    install: bool = False                   # the install step (writable root, may use network)
    tools: list[str] = []                   # host tools the subprocess fallback needs on PATH


@dataclass(frozen=True)
class RunResult:
    exit_code: int
    output: str                             # combined stdout/stderr, tail only
    duration_s: float
    network: Network = "none"               # the network the step actually had


@runtime_checkable
class Runner(Protocol):
    isolation: Isolation

    def target(self, workspace: Path, out_dir: Path) -> Target: ...

    def run(self, spec: RunSpec, workspace: Path, out_dir: Path) -> RunResult:
        """Run `spec.command` in `workspace`. Raises SandboxViolation when a limit kills it
        and SandboxUnavailable when the backend cannot run at all."""
        ...


class OutputTail:
    """Collects output from a stream in a thread, keeping the last `limit` bytes and the
    time of the last output (for stall detection)."""

    def __init__(self, limit: int = MAX_OUTPUT_BYTES) -> None:
        self.limit = limit
        self._chunks: deque[bytes] = deque()
        self._size = 0
        self._lock = threading.Lock()
        self.last_output = time.monotonic()

    def add(self, chunk: bytes) -> None:
        if not chunk:
            return
        with self._lock:
            self._chunks.append(chunk)
            self._size += len(chunk)
            while self._size > self.limit and len(self._chunks) > 1:
                self._size -= len(self._chunks.popleft())
            self.last_output = time.monotonic()

    def pump(self, stream: IO[bytes]) -> threading.Thread:
        def read() -> None:
            for line in iter(stream.readline, b""):
                self.add(line)
            stream.close()

        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        return thread

    def text(self) -> str:
        with self._lock:
            data = b"".join(self._chunks)[-self.limit:]
        return data.decode("utf-8", errors="replace").replace("\r\n", "\n")
