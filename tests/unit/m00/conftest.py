"""Shared fixtures for M00 tests."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from factory.storage.db import connect


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "factory.db"


@pytest.fixture
def raw_db(db_path: Path) -> Iterator:
    conn = connect(db_path)
    yield conn
    conn.close()
