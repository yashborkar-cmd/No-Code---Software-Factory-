"""T03-07: framework, command and mode detection (AC-M03-04)."""

from __future__ import annotations

import json
import shutil

import pytest

from factory.core.policy import Features
from factory.onboarding.detect import detect
from factory.sandbox.profiles import LanguageRegistry

from .conftest import CONFIG_DIR, REPOS


@pytest.fixture
def registry():
    return LanguageRegistry(CONFIG_DIR, Features(java_profile=True, csharp_profile=True))


def test_ac_m03_04_python_fastapi(registry):
    d = detect(REPOS / "python_fastapi", registry)
    assert (d.language, d.framework, d.package_manager, d.mode) == (
        "python", "fastapi", "pip", "full")
    assert "pip install" in d.install_command and "requirements.txt" in d.install_command
    assert d.test_command.startswith("python -m pytest")
    assert d.start_command == "python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"
    assert d.build_command.startswith("python -m compileall")
    assert d.entry_points == ["app/main.py"]


def test_ac_m03_04_node_express(registry):
    d = detect(REPOS / "node_express", registry)
    assert (d.language, d.framework, d.package_manager, d.mode) == (
        "node", "express", "npm", "full")
    assert d.install_command.startswith("npm ci --ignore-scripts")
    assert d.test_command.startswith("npm run test --")
    assert "jest-junit" in d.test_command
    assert d.start_command == "npm run start --"
    assert d.entry_points == ["src/server.js"]


def test_ac_m03_04_java_spring(registry):
    d = detect(REPOS / "java_spring", registry)
    assert (d.language, d.framework, d.package_manager, d.mode) == (
        "java", "spring-boot", "maven", "full")
    assert "dependency:go-offline" in d.install_command
    assert d.test_command.startswith("mvn -B -o")
    assert d.start_command is None
    assert d.entry_points == ["src/main/java/com/acme/shop/ShopApplication.java"]


def test_ac_m03_04_csharp_aspnet(registry):
    d = detect(REPOS / "csharp_aspnet", registry)
    assert (d.language, d.framework, d.package_manager, d.mode) == (
        "csharp", "aspnet-core", "nuget", "full")
    assert d.install_command.startswith("dotnet restore")
    assert "dotnet test" in d.test_command
    assert d.entry_points == ["Api/Program.cs"]


def test_ac_m03_04_flagged_off_languages_are_analysis_only():
    registry = LanguageRegistry(CONFIG_DIR, Features())
    for name in ("java_spring", "csharp_aspnet"):
        d = detect(REPOS / name, registry)
        assert (d.language, d.mode, d.test_command) == ("unknown", "analysis_only", None)


def test_ac_m03_04_no_tests_is_unverified(registry, tmp_path):
    work = tmp_path / "py"
    shutil.copytree(REPOS / "python_fastapi", work)
    shutil.rmtree(work / "tests")
    d = detect(work, registry)
    assert (d.mode, d.test_command) == ("unverified", None)
    assert d.install_command is not None


def test_ac_m03_04_npm_default_test_script_is_unverified(registry, tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({
        "name": "x", "dependencies": {"next": "14"},
        "scripts": {"test": 'echo "Error: no test specified" && exit 1'}}), encoding="utf-8")
    d = detect(tmp_path, registry)
    assert (d.language, d.framework, d.mode) == ("node", "nextjs", "unverified")


@pytest.mark.parametrize(("requirements", "framework"), [
    ("Flask==3.0\n", "flask"), ("Django>=5\n", "django"), ("requests\n", None)])
def test_python_frameworks_from_manifest(registry, tmp_path, requirements, framework):
    (tmp_path / "requirements.txt").write_text(requirements, encoding="utf-8")
    (tmp_path / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    assert detect(tmp_path, registry).framework == framework


def test_flask_entry_point(registry, tmp_path):
    (tmp_path / "requirements.txt").write_text("flask\n", encoding="utf-8")
    (tmp_path / "web.py").write_text("from flask import Flask\napp = Flask(__name__)\n",
                                     encoding="utf-8")
    assert detect(tmp_path, registry).entry_points == ["web.py"]


def test_nestjs_detected(registry, tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({
        "dependencies": {"@nestjs/core": "10", "express": "4"}}), encoding="utf-8")
    assert detect(tmp_path, registry).framework == "nestjs"


def test_unknown_language_analysis_only(registry, tmp_path):
    (tmp_path / "main.go").write_text("package main\n", encoding="utf-8")
    d = detect(tmp_path, registry)
    assert (d.language, d.mode, d.install_command) == ("unknown", "analysis_only", None)
