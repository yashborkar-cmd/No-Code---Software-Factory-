"""T08-06: the pre-pull list follows the enabled language profiles (and so the feature flags)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))

from pull_images import enabled_images  # noqa: E402


def config_with(tmp_path: Path, **flags) -> Path:
    config = tmp_path / "config"
    shutil.copytree(ROOT / "config", config)
    policy = yaml.safe_load((config / "policy.yaml").read_text(encoding="utf-8"))
    policy["features"].update(flags)
    (config / "policy.yaml").write_text(yaml.safe_dump(policy), encoding="utf-8")
    return config


def test_only_python_and_node_images_with_the_default_flags(tmp_path):
    images = enabled_images(config_with(tmp_path))
    assert "python:3.12-slim" in images and "node:20-bookworm-slim" in images
    assert not any("maven" in i or "gradle" in i or "dotnet" in i for i in images)
    assert images == sorted(set(images))


def test_java_and_csharp_images_join_when_their_flags_are_on(tmp_path):
    images = enabled_images(config_with(tmp_path, java_profile=True, csharp_profile=True))
    assert "maven:3.9-eclipse-temurin-21" in images and "gradle:8.10-jdk21" in images
    assert "mcr.microsoft.com/dotnet/sdk:8.0" in images


def test_list_mode_prints_the_images_without_docker(tmp_path):
    config = config_with(tmp_path)
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "pull_images.py"), "--list",
                             "--config-dir", str(config)], capture_output=True, text=True,
                            cwd=ROOT, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "python:3.12-slim" in result.stdout.split()
