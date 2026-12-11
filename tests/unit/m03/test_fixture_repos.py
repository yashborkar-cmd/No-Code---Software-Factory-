"""T03-06: the sample repositories exist and M02's registry recognises them."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

from factory.core.policy import Features
from factory.sandbox.profiles import LanguageRegistry

from .conftest import CONFIG_DIR, REPOS

EXPECTED = {"python_fastapi": "python", "node_express": "node", "java_spring": "java",
            "csharp_aspnet": "csharp", "secrets_repo": "python"}


@pytest.mark.parametrize(("name", "language"), sorted(EXPECTED.items()))
def test_sample_repo_detected(name, language):
    registry = LanguageRegistry(CONFIG_DIR, Features(java_profile=True, csharp_profile=True))
    profile = registry.detect(REPOS / name)
    assert profile is not None and profile.id == language


def test_python_sample_passes_its_tests(tmp_path):
    work = tmp_path / "py"
    shutil.copytree(REPOS / "python_fastapi", work)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                            cwd=work, env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed" in result.stdout


def test_sample_repos_have_lf_endings():
    for path in REPOS.rglob("*"):
        if path.is_file():
            assert b"\r\n" not in path.read_bytes(), path
