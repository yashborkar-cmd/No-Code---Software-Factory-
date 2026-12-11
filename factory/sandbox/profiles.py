"""Language profiles: everything language-specific lives in `config/languages/*.yaml`.

A profile says how to detect a project, which image runs it, how to install, compile,
lint, test and start it, and where JUnit XML lands. Commands are templates resolved by
`factory.sandbox.commands` from the profile and the project's own manifest; nothing
outside the profile ever becomes a command.

A profile with a `feature_flag` that is off is treated as missing (analysis-only).
"""

from __future__ import annotations

import logging
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from factory.core.errors import ConfigError
from factory.core.policy import Features

log = logging.getLogger(__name__)

LEVEL_NAMES = ("compile", "import", "lint", "contract", "acceptance")


class _ProfileModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, frozen=True)


class Cond(_ProfileModel):
    """When a variant applies. Every given condition must hold."""

    when_file: str | None = None            # a file exists in the workspace root
    when_dep: list[str] = []                # all named packages are dependencies
    when_script: str | None = None          # the test script contains this text


class CommandVariant(Cond):
    command: str
    test_filter: str | None = None          # test variants: overrides the profile's filter


class JUnitVariant(Cond):
    env: dict[str, str] = {}
    extra_args: str = ""
    path: str                               # glob, relative to the output dir ({out})
    workspace_path: bool = False            # True: `path` is relative to the workspace


class PackageManager(_ProfileModel):
    name: str
    lockfile: str | None                    # None: the default when no lockfile is present
    install: str | None                     # None: nothing to install
    run: str | None = None                  # template for `{script:NAME}`, e.g. "npm run {name} --"
    image: str | None = None                # overrides the profile image (e.g. Gradle vs Maven)


class LintSpec(_ProfileModel):
    command: str
    # Finding codes (prefixes) that fail the level. Empty: any finding fails it.
    blocking: list[str] = []
    # Regex with named groups `path`, `line`, `code`, `message` for one finding per line.
    finding_pattern: str = (r"^(?P<path>(?:[A-Za-z]:)?[^:\s]+):(?P<line>\d+):(?:\d+:)?\s*"
                            r"(?P<code>[A-Z]+\d+)\s+(?P<message>.*)$")


class IdRewrite(_ProfileModel):
    """`re.sub(pattern, replace, test_id)`: turns a report's JUnit test id into the id the
    test runner's filter understands."""

    pattern: str
    replace: str

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, value: str) -> str:
        import re

        re.compile(value)
        return value


class Detect(_ProfileModel):
    files_any: list[str] = []               # file names in the workspace root
    globs_any: list[str] = []               # globs, checked in the root and one level down

    @field_validator("files_any", "globs_any")
    @classmethod
    def _relative(cls, values: list[str]) -> list[str]:
        for value in values:
            if value.startswith(("/", "\\")) or ".." in value.replace("\\", "/").split("/"):
                raise ValueError(f"detect patterns must be relative: {value!r}")
        return values


class LanguageProfile(_ProfileModel):
    id: str
    priority: int = 50                      # lower wins when several profiles match
    detect: Detect
    image: str                              # default image
    image_template: str | None = None       # e.g. "python:{version}-slim"
    version_from: list[str] = []            # ".nvmrc" or "package.json#engines.node"
    version_pattern: str = r"(\d+(?:\.\d+)?)"
    package_managers: list[PackageManager] = []
    env: dict[str, str] = {}                # added to every step
    compile: list[CommandVariant] = []      # first matching variant wins
    import_: list[CommandVariant] = Field(default=[], alias="import")
    lint: LintSpec | None = None
    test: str | list[CommandVariant] | None = None
    # `{id}`: repeated per test id (space-joined). `{ids}`: all ids, each wrapped by
    # `test_filter_item` and joined by `test_filter_join`, quoted once as one argument.
    test_filter: str | None = None
    test_filter_item: str = "{id}"
    test_filter_join: str = ","
    test_id_map: list[IdRewrite] = []       # applied in order to every test id
    contract_filter: str | None = None      # selects contract tests for the contract level
    junit: list[JUnitVariant] = []
    ok_exit_codes: dict[str, list[int]] = {}  # per level; default [0]
    start: str | None = None
    port_env: str | None = None
    default_port: int = 8000
    health_paths: list[str] = ["/health", "/"]
    cache_dir: str | None = None
    host_tools: list[str] = []              # needed on the host for the subprocess fallback
    feature_flag: str | None = None
    dockerfile: str | None = None           # template for generated preview Dockerfiles

    @field_validator("ok_exit_codes")
    @classmethod
    def _known_levels(cls, value: dict[str, list[int]]) -> dict[str, list[int]]:
        unknown = set(value) - set(LEVEL_NAMES)
        if unknown:
            raise ValueError(f"unknown levels in ok_exit_codes: {sorted(unknown)}")
        return value

    def ok_codes(self, level: str) -> list[int]:
        return self.ok_exit_codes.get(level, [0])


def load_profile(path: Path) -> LanguageProfile:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read language profile {path}: {exc}") from exc
    try:
        profile = LanguageProfile.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"invalid language profile {path}: {exc}") from exc
    if profile.id != Path(path).stem:
        raise ConfigError(f"profile id {profile.id!r} does not match file name {path}")
    return profile


def _matches(workspace: Path, detect: Detect) -> bool:
    if any((workspace / name).is_file() for name in detect.files_any):
        return True
    for pattern in detect.globs_any:
        if any(p.is_file() for p in workspace.glob(pattern)):
            return True
        if any(p.is_file() for p in workspace.glob(f"*/{pattern}")):
            return True
    return False


class LanguageRegistry:
    """All language profiles in `<config_dir>/languages/`, filtered by feature flags."""

    def __init__(self, config_dir: Path | str | None = None,
                 features: Features | None = None) -> None:
        if config_dir is None:
            from factory.core.settings import get_settings

            config_dir = get_settings().factory_config_dir
        self.directory = Path(config_dir) / "languages"
        self.features = features or Features()
        if not self.directory.is_dir():
            raise ConfigError(f"language profile folder not found: {self.directory}")
        self._all: dict[str, LanguageProfile] = {}
        for path in sorted(self.directory.glob("*.yaml")):
            profile = load_profile(path)
            self._all[profile.id] = profile

    def _enabled(self, profile: LanguageProfile) -> bool:
        if profile.feature_flag is None:
            return True
        if profile.feature_flag not in Features.model_fields:
            raise ConfigError(f"profile {profile.id} names unknown flag {profile.feature_flag!r}")
        return bool(getattr(self.features, profile.feature_flag))

    def ids(self) -> list[str]:
        """Enabled profile ids."""
        return [pid for pid, p in self._all.items() if self._enabled(p)]

    def has(self, profile_id: str) -> bool:
        profile = self._all.get(profile_id)
        return profile is not None and self._enabled(profile)

    def get(self, profile_id: str) -> LanguageProfile:
        """The enabled profile with this id. Raises ConfigError if unknown or flagged off."""
        if not self.has(profile_id):
            raise ConfigError(f"unknown or disabled language profile: {profile_id!r}")
        return self._all[profile_id]

    def detect(self, workspace: Path | str) -> LanguageProfile | None:
        """The enabled profile that matches the workspace, lowest priority number first.
        None means analysis-only."""
        root = Path(workspace)
        candidates = sorted((p for p in self._all.values() if self._enabled(p)),
                            key=lambda p: (p.priority, p.id))
        for profile in candidates:
            if _matches(root, profile.detect):
                return profile
        return None
