"""T02-01: profile model, registry, detection, feature flags (AC-M02-01)."""

from pathlib import Path

import pytest

from factory.core.errors import ConfigError
from factory.core.policy import Features
from factory.sandbox.profiles import LanguageProfile, LanguageRegistry, load_profile

from .conftest import CONFIG_DIR


def _write_profiles(root: Path, profiles: dict[str, str]) -> Path:
    folder = root / "languages"
    folder.mkdir(parents=True)
    for name, text in profiles.items():
        (folder / f"{name}.yaml").write_text(text, encoding="utf-8")
    return root


FLAGGED = """
id: java
priority: 10
detect: {files_any: [pom.xml]}
image: maven:3-eclipse-temurin-21
feature_flag: java_profile
"""

PLAIN = """
id: python
detect: {files_any: [requirements.txt]}
image: python:3.12-slim
"""


def test_ac_m02_01_detects_python(registry, fixtures_dir):
    profile = registry.detect(fixtures_dir / "detect" / "python_app")
    assert profile is not None and profile.id == "python"


def test_ac_m02_01_detects_python_from_source_only(registry, fixtures_dir):
    profile = registry.detect(fixtures_dir / "detect" / "plain_py")
    assert profile is not None and profile.id == "python"


def test_ac_m02_01_detects_node(registry, fixtures_dir):
    profile = registry.detect(fixtures_dir / "detect" / "node_app")
    assert profile is not None and profile.id == "node"


def test_ac_m02_01_priority_decides_mixed_repo(registry, fixtures_dir):
    assert registry.detect(fixtures_dir / "detect" / "mixed").id == "python"


def test_ac_m02_01_unknown_language_is_none(registry, fixtures_dir):
    assert registry.detect(fixtures_dir / "detect" / "empty") is None


def test_ac_m02_01_flagged_profile_ignored_when_flag_off(tmp_path):
    config = _write_profiles(tmp_path, {"java": FLAGGED, "python": PLAIN})
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "pom.xml").write_text("<project/>", encoding="utf-8")
    off = LanguageRegistry(config, Features())
    assert off.detect(tmp_path / "repo") is None
    assert not off.has("java")
    assert off.ids() == ["python"]
    with pytest.raises(ConfigError):
        off.get("java")
    on = LanguageRegistry(config, Features(java_profile=True))
    assert on.detect(tmp_path / "repo").id == "java"
    assert on.get("java").image.startswith("maven")


def test_get_unknown_profile_raises(registry):
    with pytest.raises(ConfigError):
        registry.get("cobol")


def test_shipped_profiles_load():
    for path in (CONFIG_DIR / "languages").glob("*.yaml"):
        assert isinstance(load_profile(path), LanguageProfile)


def test_profile_id_must_match_file_name(tmp_path):
    config = _write_profiles(tmp_path, {"node": PLAIN})
    with pytest.raises(ConfigError, match="does not match"):
        LanguageRegistry(config)


def test_invalid_profile_raises_config_error(tmp_path):
    config = _write_profiles(tmp_path, {"python": "id: python\nunknown_key: 1\n"})
    with pytest.raises(ConfigError):
        LanguageRegistry(config)


def test_unknown_feature_flag_is_config_error(tmp_path):
    config = _write_profiles(tmp_path, {"python": PLAIN + "feature_flag: no_such_flag\n"})
    with pytest.raises(ConfigError):
        LanguageRegistry(config).ids()


def test_detect_patterns_must_be_relative(tmp_path):
    bad = "id: python\ndetect: {files_any: ['../x']}\nimage: i\n"
    config = _write_profiles(tmp_path, {"python": bad})
    with pytest.raises(ConfigError):
        LanguageRegistry(config)


def test_missing_profile_folder(tmp_path):
    with pytest.raises(ConfigError):
        LanguageRegistry(tmp_path)


def test_ok_codes_default(registry):
    python = registry.get("python")
    assert python.ok_codes("compile") == [0]
    assert 5 in python.ok_codes("import")
