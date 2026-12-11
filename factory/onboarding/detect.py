"""Language, framework, package manager, commands and mode, on top of M02's registry.

The commands stored on the profile are descriptive (shown on the board and in prompts);
M02 always rebuilds the commands it runs from the language profile itself.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from factory.onboarding.files import ANALYSIS_SKIP_DIRS, read_text, walk
from factory.sandbox.commands import (
    CommandBuilder,
    Target,
    choose_package_manager,
    resolve_asgi_app,
    resolve_entry,
)
from factory.sandbox.profiles import LanguageProfile, LanguageRegistry
from factory.schemas.project import LanguageId, ProjectMode

DISPLAY_TARGET = Target(work="/work", out="/out", pathsep=":", shell="sh")
_NPM_DEFAULT_TEST = "no test specified"
_PY_TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test)\.py$")
_JAVA_MAIN = re.compile(r"public\s+static\s+void\s+main\s*\(")
_FLASK_APP = re.compile(r"^\s*\w+\s*=\s*Flask\s*\(", re.MULTILINE)
_DOTNET_TEST_PKG = re.compile(r"Microsoft\.NET\.Test\.Sdk|xunit|nunit|MSTest", re.IGNORECASE)
_MAX_SCAN_FILES = 400


@dataclass
class Detection:
    language: LanguageId
    profile_id: str | None
    framework: str | None
    package_manager: str | None
    install_command: str | None
    build_command: str | None
    test_command: str | None
    start_command: str | None
    entry_points: list[str] = field(default_factory=list)
    mode: ProjectMode = ProjectMode.analysis_only


def _files(base: Path) -> list[str]:
    files: list[str] = []
    for entry in walk(base, skip_dirs=ANALYSIS_SKIP_DIRS, skip_env=True):
        files.append(entry.relative)
        if len(files) >= 5000:
            break
    return files


def _read(base: Path, relative: str) -> str:
    path = base / relative
    return read_text(path) if path.is_file() else ""


def _package_json(base: Path) -> dict:
    try:
        data = json.loads(_read(base, "package.json") or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _node_deps(base: Path) -> set[str]:
    data = _package_json(base)
    deps: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        section = data.get(key)
        if isinstance(section, dict):
            deps.update(section)
    return deps


def _python_manifest(base: Path) -> str:
    return "\n".join(_read(base, name).lower() for name in
                     ("requirements.txt", "pyproject.toml", "Pipfile", "setup.py", "setup.cfg"))


def _python_framework(base: Path, files: list[str]) -> str | None:
    text = _python_manifest(base)
    for name in ("fastapi", "django", "flask"):
        if re.search(rf"(^|[\s\"'\[,]){name}\b", text, re.MULTILINE):
            return name
    imports = "\n".join(_read(base, f) for f in files if f.endswith(".py")
                        and f.count("/") <= 2)[:200_000]
    for name in ("fastapi", "django", "flask"):
        if re.search(rf"^\s*(from|import)\s+{name}\b", imports, re.MULTILINE):
            return name
    return None


def _node_framework(base: Path) -> str | None:
    deps = _node_deps(base)
    for dep, name in (("@nestjs/core", "nestjs"), ("next", "nextjs"), ("express", "express")):
        if dep in deps:
            return name
    return None


def _java_framework(base: Path, files: list[str]) -> str | None:
    manifests = [f for f in files if f.rsplit("/", 1)[-1] in
                 ("pom.xml", "build.gradle", "build.gradle.kts")]
    return "spring-boot" if any("spring-boot" in _read(base, f) for f in manifests) else None


def _csharp_framework(base: Path, files: list[str]) -> str | None:
    for relative in (f for f in files if f.endswith(".csproj")):
        text = _read(base, relative)
        if "Microsoft.NET.Sdk.Web" in text or "Microsoft.AspNetCore" in text:
            return "aspnet-core"
    return None


def _has_tests(language: str, base: Path, files: list[str]) -> bool:
    if language == "python":
        return any(_PY_TEST_FILE.search(f) for f in files)
    if language == "node":
        script = _package_json(base).get("scripts", {})
        test = script.get("test") if isinstance(script, dict) else None
        return isinstance(test, str) and bool(test.strip()) and _NPM_DEFAULT_TEST not in test
    if language == "java":
        return any("/src/test/" in f"/{f}" for f in files)
    if language == "csharp":
        return any(_DOTNET_TEST_PKG.search(_read(base, f)) for f in files
                   if f.endswith(".csproj"))
    return False


def _entry_points(language: str, framework: str | None, base: Path,
                  files: list[str]) -> list[str]:
    found: list[str] = []
    if language == "python":
        asgi = resolve_asgi_app(base)
        if asgi:
            found.append(asgi.split(":", 1)[0].replace(".", "/") + ".py")
        if framework == "django" and "manage.py" in files:
            found.append("manage.py")
        for relative in files[:_MAX_SCAN_FILES]:
            if relative.endswith(".py") and _FLASK_APP.search(_read(base, relative)):
                found.append(relative)
        found += [f for f in ("main.py", "app.py") if f in files]
    elif language == "node":
        entry = resolve_entry(base)
        if entry:
            found.append(entry)
    elif language == "java":
        for relative in (f for f in files if f.endswith(".java") and "/test/" not in f"/{f}"):
            if _JAVA_MAIN.search(_read(base, relative)):
                found.append(relative)
    elif language == "csharp":
        found += [f for f in files if f.rsplit("/", 1)[-1] == "Program.cs"]
    return list(dict.fromkeys(found))


_FRAMEWORKS = {
    "python": lambda base, files: _python_framework(base, files),
    "node": lambda base, files: _node_framework(base),
    "java": _java_framework,
    "csharp": _csharp_framework,
}


def _language_id(profile: LanguageProfile | None) -> LanguageId:
    if profile is None:
        return LanguageId.unknown
    try:
        return LanguageId(profile.id)
    except ValueError:
        return LanguageId.unknown


def detect(base: Path, registry: LanguageRegistry) -> Detection:
    """Everything onboarding knows about how to build and run the project in `base`."""
    base = Path(base)
    profile = registry.detect(base)
    if profile is None:
        return Detection(language=LanguageId.unknown, profile_id=None, framework=None,
                         package_manager=None, install_command=None, build_command=None,
                         test_command=None, start_command=None, mode=ProjectMode.analysis_only)
    files = _files(base)
    language = profile.id
    framework = _FRAMEWORKS.get(language, lambda *_: None)(base, files)
    builder = CommandBuilder(profile, base, DISPLAY_TARGET)
    manager = choose_package_manager(profile, base)
    test = builder.test() if _has_tests(language, base, files) else None
    return Detection(
        language=_language_id(profile), profile_id=profile.id, framework=framework,
        package_manager=manager.name if manager else None,
        install_command=builder.install(), build_command=builder.compile(),
        test_command=test.command if test else None,
        start_command=builder.start(profile.default_port),
        entry_points=_entry_points(language, framework, base, files),
        mode=ProjectMode.full if test else ProjectMode.unverified)
