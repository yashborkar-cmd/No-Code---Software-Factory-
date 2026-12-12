"""T08-01 (AC-M08-04): the setup scripts name every missing prerequisite, on Windows and on
Linux. The scripts run with an empty PATH so Python, Git and Docker are all "missing"."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
EMPTY = "C:\\nonexistent-bin" if os.name == "nt" else "/nonexistent-bin"


def run(cmd: list[str], path: str = EMPTY) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k.upper() not in {"PATH"}}
    env["PATH"] = path
    if os.name == "nt":
        env.setdefault("SystemRoot", os.environ.get("SystemRoot", "C:\\Windows"))
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env, timeout=120)


def assert_names_each_missing_prerequisite(result: subprocess.CompletedProcess) -> None:
    out = result.stdout
    assert result.returncode == 1, out + result.stderr
    for name in ("Python 3.11", "Git", "Docker"):
        line = next((ln for ln in out.splitlines() if "[MISSING]" in ln and name in ln), None)
        assert line, f"{name} is not reported as missing:\n{out}"
    assert "https://" in out                                  # each line says where to get it


@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell on this host")
def test_ac_m08_04_setup_sh_reports_each_missing_prerequisite():
    result = run([shutil.which("sh"), "scripts/setup.sh", "--check"])
    assert_names_each_missing_prerequisite(result)


@pytest.mark.skipif(os.name != "nt", reason="PowerShell script, checked on Windows")
def test_ac_m08_04_setup_ps1_reports_each_missing_prerequisite():
    powershell = Path(os.environ.get("SystemRoot", "C:\\Windows")) / (
        "System32/WindowsPowerShell/v1.0/powershell.exe")
    result = run([str(powershell), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                  "scripts/setup.ps1", "-Check"])
    assert_names_each_missing_prerequisite(result)


@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell on this host")
def test_setup_sh_check_finds_python_when_it_is_on_the_path():
    python_dir = str(Path(sys.executable).parent)
    shell_dir = str(Path(shutil.which("sh")).parent)
    result = run([shutil.which("sh"), "scripts/setup.sh", "--check"],
                 path=os.pathsep.join([python_dir, shell_dir]))
    assert "[ok]      Python" in result.stdout
    assert not any("[MISSING]" in ln and "Python" in ln for ln in result.stdout.splitlines())
