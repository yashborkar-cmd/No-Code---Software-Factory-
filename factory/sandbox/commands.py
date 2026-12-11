"""Turn a language profile plus the project's own manifest into concrete commands.

Every command comes from a profile template. The only caller-supplied values that ever
reach a command are test ids, and those are validated and shell-quoted for the target.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Literal

from factory.core.errors import ConfigError, SandboxError
from factory.core.paths import is_safe_relative
from factory.sandbox.profiles import Cond, LanguageProfile, PackageManager

_PLACEHOLDER = re.compile(r"\{(\w+)(?::([\w:.-]+))?\}")
_SCRIPT_NAME = re.compile(r"^[A-Za-z0-9:_.-]{1,64}$")
_VERSION = re.compile(r"^\d+(?:\.\d+)*$")
_ENTRY_CANDIDATES = ("index.js", "server.js", "app.js", "main.js", "src/index.js",
                     "src/server.js", "src/app.js", "src/main.js")
_ASGI = re.compile(r"^(\w+)\s*=\s*(?:fastapi\.)?(?:FastAPI|Starlette)\s*\(", re.MULTILINE)
_SKIP_DIRS = {".factory", ".git", ".venv", "venv", "node_modules", "__pycache__", "tests"}


@dataclass(frozen=True)
class Target:
    """Where commands run: paths as the command sees them and the shell that runs them."""

    work: str
    out: str
    pathsep: str
    shell: Literal["sh", "cmd"]

    def quote(self, value: str) -> str:
        if self.shell == "sh":
            return shlex.quote(value)
        if any(ch in value for ch in '"%!^'):
            raise SandboxError("test id contains characters that cannot be quoted for cmd")
        return subprocess.list2cmdline([value])


@dataclass(frozen=True)
class TestCommand:
    __test__ = False  # not a pytest test class

    command: str
    env: dict[str, str] = field(default_factory=dict)
    junit_glob: str | None = None           # relative to the output dir (or workspace)
    junit_in_workspace: bool = False


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _package_json(workspace: Path) -> dict:
    return _read_json(workspace / "package.json")


def _dependencies(workspace: Path) -> set[str]:
    pkg = _package_json(workspace)
    names: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        section = pkg.get(key)
        if isinstance(section, dict):
            names.update(section)
    requirements = workspace / "requirements.txt"
    if requirements.is_file():
        for line in requirements.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(r"^\s*([A-Za-z0-9_.-]+)", line)
            if match:
                names.add(match.group(1).lower())
    return names


def _scripts(workspace: Path) -> dict[str, str]:
    scripts = _package_json(workspace).get("scripts")
    if not isinstance(scripts, dict):
        return {}
    return {k: v for k, v in scripts.items() if isinstance(k, str) and isinstance(v, str)}


def _holds(cond: Cond, workspace: Path) -> bool:
    if cond.when_file and not (workspace / cond.when_file).is_file():
        return False
    if cond.when_dep and not set(cond.when_dep) <= _dependencies(workspace):
        return False
    return not (cond.when_script and cond.when_script not in _scripts(workspace).get("test", ""))


def choose_package_manager(profile: LanguageProfile, workspace: Path) -> PackageManager | None:
    """The first package manager whose lockfile is present, else the default (lockfile null)."""
    for pm in profile.package_managers:
        if pm.lockfile and (workspace / pm.lockfile).is_file():
            return pm
    return next((pm for pm in profile.package_managers if pm.lockfile is None), None)


def pick_version(profile: LanguageProfile, workspace: Path) -> str | None:
    """Language version from the project (`.nvmrc`, `package.json#engines.node`, ...)."""
    for source in profile.version_from:
        file_name, _, json_path = source.partition("#")
        if not is_safe_relative(file_name):
            continue
        path = workspace / file_name
        if not path.is_file():
            continue
        if json_path:
            value: object = _read_json(path)
            for key in json_path.split("."):
                value = value.get(key) if isinstance(value, dict) else None
            text = value if isinstance(value, str) else ""
        else:
            text = path.read_text(encoding="utf-8", errors="replace")[:200]
        match = re.search(profile.version_pattern, text)
        if match and _VERSION.match(match.group(1)):
            return match.group(1)
    return None


def image_for(profile: LanguageProfile, workspace: Path) -> str:
    pm = choose_package_manager(profile, workspace)
    if pm is not None and pm.image:
        return pm.image
    version = pick_version(profile, workspace)
    if version and profile.image_template:
        return profile.image_template.format(version=version)
    return profile.image


def resolve_entry(workspace: Path) -> str | None:
    """Node entry file: `package.json` main, else a conventional name."""
    main = _package_json(workspace).get("main")
    candidates = ([main] if isinstance(main, str) else []) + list(_ENTRY_CANDIDATES)
    for candidate in candidates:
        if is_safe_relative(candidate) and (workspace / candidate).is_file():
            return candidate.replace("\\", "/")
    return None


def resolve_asgi_app(workspace: Path) -> str | None:
    """`module:variable` of the first FastAPI/Starlette app, shallowest file first."""
    files = sorted(
        (p for p in workspace.rglob("*.py")
         if not _SKIP_DIRS.intersection(p.relative_to(workspace).parts[:-1])),
        key=lambda p: (len(p.relative_to(workspace).parts), str(p)))
    for path in files[:200]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        match = _ASGI.search(text)
        if match:
            module = ".".join(path.relative_to(workspace).with_suffix("").parts)
            return f"{module}:{match.group(1)}"
    return None


def _check_test_id(test_id: str) -> str:
    if not isinstance(test_id, str) or not test_id or len(test_id) > 500:
        raise SandboxError("invalid test id")
    if any(ord(ch) < 32 for ch in test_id):
        raise SandboxError("test id contains control characters")
    return test_id


class CommandBuilder:
    """Concrete commands for one profile, one workspace and one target."""

    def __init__(self, profile: LanguageProfile, workspace: Path, target: Target) -> None:
        self.profile = profile
        self.workspace = Path(workspace)
        self.target = target

    @cached_property
    def package_manager(self) -> PackageManager | None:
        return choose_package_manager(self.profile, self.workspace)

    def _render(self, template: str, extra: dict[str, str | None] | None = None) -> str | None:
        """Fill placeholders. Returns None when a needed value is missing (step skipped)."""
        values: dict[str, str | None] = {
            "work": self.target.work, "out": self.target.out, "pathsep": self.target.pathsep,
            **(extra or {})}
        missing = False

        def fill(match: re.Match[str]) -> str:
            nonlocal missing
            name, arg = match.group(1), match.group(2)
            if name == "script":
                value = self._script(arg)
            elif name in values:
                value = values[name]
            elif name == "entry":
                value = resolve_entry(self.workspace)
            elif name == "asgi_app":
                value = resolve_asgi_app(self.workspace)
            else:
                raise ConfigError(f"profile {self.profile.id}: unknown placeholder {{{name}}}")
            if value is None:
                missing = True
                return ""
            return value

        result = _PLACEHOLDER.sub(fill, template)
        return None if missing else result.strip()

    def _script(self, name: str | None) -> str | None:
        if not name or not _SCRIPT_NAME.match(name) or name not in _scripts(self.workspace):
            return None
        pm = self.package_manager
        if pm is None or pm.run is None:
            return None
        return pm.run.format(name=name)

    def _variant(self, variants: list) -> object | None:
        return next((v for v in variants if _holds(v, self.workspace)), None)

    def env(self) -> dict[str, str]:
        return {k: self._render(v) or "" for k, v in self.profile.env.items()}

    def install(self) -> str | None:
        pm = self.package_manager
        return self._render(pm.install) if pm and pm.install else None

    def compile(self) -> str | None:
        variant = self._variant(self.profile.compile)
        return self._render(variant.command) if variant else None

    def import_check(self) -> str | None:
        variant = self._variant(self.profile.import_)
        return self._render(variant.command) if variant else None

    def lint(self) -> str | None:
        return self._render(self.profile.lint.command) if self.profile.lint else None

    def test(self, test_ids: list[str] | None = None, *, contract: bool = False
             ) -> TestCommand | None:
        template = self.profile.test
        test_filter = self.profile.test_filter
        if isinstance(template, list):
            variant = self._variant(template)
            template = variant.command if variant else None
            if variant is not None and variant.test_filter:
                test_filter = variant.test_filter
        if not template:
            return None
        junit = self._variant(self.profile.junit)
        filters: list[str] = []
        if contract and self.profile.contract_filter:
            filters.append(self.profile.contract_filter)
        if test_ids and test_filter:
            ids = [self.runner_id(_check_test_id(test_id)) for test_id in test_ids]
            if "{ids}" in test_filter:
                joined = self.profile.test_filter_join.join(
                    self.profile.test_filter_item.replace("{id}", i) for i in ids)
                filters.append(test_filter.replace("{ids}", self.target.quote(joined)))
            else:
                for test_id in ids:
                    filters.append(test_filter.replace("{id}", self.target.quote(test_id)))
        command = self._render(template, {
            "test_filter": " ".join(filters),
            "junit_args": self._render(junit.extra_args) if junit else "",
        })
        if command is None:
            return None
        env = self.env()
        if junit:
            env.update({k: self._render(v) or "" for k, v in junit.env.items()})
        return TestCommand(command=command, env=env,
                           junit_glob=junit.path if junit else None,
                           junit_in_workspace=bool(junit and junit.workspace_path))

    def runner_id(self, test_id: str) -> str:
        """A report test id (JUnit `classname::name`) in the runner's own filter syntax."""
        for rule in self.profile.test_id_map:
            test_id = re.sub(rule.pattern, rule.replace, test_id)
        return _check_test_id(test_id.strip())

    def start(self, port: int) -> str | None:
        if not self.profile.start:
            return None
        return self._render(self.profile.start, {"port": str(int(port))})
