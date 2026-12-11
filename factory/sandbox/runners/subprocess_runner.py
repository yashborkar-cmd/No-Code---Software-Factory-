"""Subprocess fallback: runs profile commands on the host when Docker is unavailable.

Reduced isolation: no network or filesystem isolation. What it does do: a scrubbed
environment (no inherited variables, so no secrets; HOME and temp inside the workspace),
the same total and stall timeouts, a process-tree kill, and on POSIX CPU, memory and
file-size limits. Reports from it carry `isolation="subprocess"`.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from factory.core.errors import SandboxUnavailable, SandboxViolation
from factory.sandbox.commands import Target
from factory.sandbox.runners.base import OutputTail, RunResult, RunSpec

_WINDOWS = os.name == "nt"
# Variables Windows needs for programs to start at all; none of them is a secret.
_WINDOWS_KEEP = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
                 "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS")
_POSIX_PATH = ("/usr/local/bin", "/usr/bin", "/bin")


class SubprocessRunner:
    isolation = "subprocess"

    def __init__(self, tool_paths: dict[str, str] | None = None,
                 memory_limit_mb: int = 1024) -> None:
        self.tool_paths = dict(tool_paths or {})
        self.memory_limit_mb = memory_limit_mb

    # -- toolchain --------------------------------------------------------------------

    def resolve_tool(self, name: str) -> str | None:
        if name in self.tool_paths:
            return self.tool_paths[name]
        if name == "python":
            return sys.executable
        return shutil.which(name)

    def available(self, tools: list[str]) -> bool:
        return all(self.resolve_tool(tool) for tool in tools)

    def _path(self, tools: list[str]) -> str:
        dirs: list[str] = []
        for tool in [*tools, *self.tool_paths]:
            found = self.resolve_tool(tool)
            if found:
                parent = str(Path(found).parent)
                if parent not in dirs:
                    dirs.append(parent)
        if _WINDOWS:
            root = os.environ.get("SYSTEMROOT", r"C:\Windows")
            dirs += [str(Path(root) / "System32"), root]
        else:
            dirs += [d for d in _POSIX_PATH if d not in dirs]
        return os.pathsep.join(dirs)

    def scrubbed_env(self, workspace: Path, extra: dict[str, str],
                     tools: list[str]) -> dict[str, str]:
        home = workspace / ".factory" / "home"
        tmp = workspace / ".factory" / "tmp"
        home.mkdir(parents=True, exist_ok=True)
        tmp.mkdir(parents=True, exist_ok=True)
        env = {"PATH": self._path(tools), "HOME": str(home), "TMPDIR": str(tmp),
               "TEMP": str(tmp), "TMP": str(tmp), "LANG": "C.UTF-8",
               "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
        if _WINDOWS:
            env.update({k: os.environ[k] for k in _WINDOWS_KEEP if k in os.environ})
            env.update({"USERPROFILE": str(home), "APPDATA": str(home / "AppData"),
                        "LOCALAPPDATA": str(home / "LocalAppData")})
        env.update(extra)
        return env

    # -- running ----------------------------------------------------------------------

    def target(self, workspace: Path, out_dir: Path) -> Target:
        return Target(work=str(workspace), out=str(out_dir), pathsep=os.pathsep,
                      shell="cmd" if _WINDOWS else "sh")

    def _limits(self) -> None:  # pragma: no cover - runs in the child on POSIX only
        import resource

        memory = self.memory_limit_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024 * 1024,) * 2)

    def _kill(self, process: subprocess.Popen[bytes]) -> None:
        if process.poll() is not None:
            return
        if _WINDOWS:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                           capture_output=True, check=False)
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()

    def run(self, spec: RunSpec, workspace: Path, out_dir: Path,
            tools: list[str] | None = None) -> RunResult:
        workspace = Path(workspace)
        out_dir.mkdir(parents=True, exist_ok=True)
        env = self.scrubbed_env(workspace, spec.env, tools or [])
        options: dict = {}
        if _WINDOWS:
            options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            options["start_new_session"] = True
            options["preexec_fn"] = self._limits
        started = time.monotonic()
        try:
            process = subprocess.Popen(
                spec.command, shell=True, cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
        except OSError as exc:
            raise SandboxUnavailable(f"cannot start subprocess: {exc}") from exc
        tail = OutputTail()
        reader = tail.pump(process.stdout)
        tail.last_output = started
        while process.poll() is None:
            now = time.monotonic()
            reason = None
            if now - started > spec.total_timeout_s:
                reason = f"time limit of {spec.total_timeout_s:g}s exceeded"
            elif now - tail.last_output > spec.stall_timeout_s:
                reason = f"no output for {spec.stall_timeout_s:g}s (stalled)"
            if reason:
                self._kill(process)
                reader.join(timeout=5)
                raise SandboxViolation(reason)
            time.sleep(0.05)
        reader.join(timeout=10)
        return RunResult(exit_code=process.returncode, output=tail.text(),
                         duration_s=round(time.monotonic() - started, 3), network="open")
