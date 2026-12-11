"""Shared fixtures for M02 unit tests."""

from pathlib import Path

import pytest

from factory.core.policy import Features
from factory.sandbox.profiles import LanguageRegistry

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = REPO_ROOT / "config"
FIXTURES = REPO_ROOT / "fixtures" / "sandbox"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def registry() -> LanguageRegistry:
    """Shipped profiles with every flag off."""
    return LanguageRegistry(CONFIG_DIR, Features())


@pytest.fixture
def all_flags_registry() -> LanguageRegistry:
    return LanguageRegistry(CONFIG_DIR, Features(java_profile=True, csharp_profile=True))
