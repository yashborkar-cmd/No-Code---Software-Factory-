"""Shared fixtures for M06 tests: a seeded temporary database and a test client."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from factory.core.policy import Policy
from factory.core.settings import get_settings
from factory.storage.migrate import open_database

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture
def web_env(tmp_path: Path, monkeypatch) -> dict:
    """Isolated data dir, workspaces dir, allowed root and policy file."""
    data, work, allowed = tmp_path / "data", tmp_path / "workspaces", tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setenv("FACTORY_DATA_DIR", str(data))
    monkeypatch.setenv("FACTORY_WORKSPACES_DIR", str(work))
    monkeypatch.setenv("FACTORY_ALLOWED_ROOTS", str(allowed))
    monkeypatch.setenv("AUTH_MODE", "none")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    get_settings.cache_clear()
    policy = yaml.safe_load((ROOT / "config" / "policy.yaml").read_text(encoding="utf-8"))
    policy_path = tmp_path / "policy.yaml"

    def write_policy(**features: bool) -> Path:
        data_ = {**policy, "features": {**policy["features"], **features}}
        Policy.model_validate(data_)
        policy_path.write_text(yaml.safe_dump(data_), encoding="utf-8")
        return policy_path

    write_policy()
    yield {"data": data, "work": work, "allowed": allowed, "policy_path": policy_path,
           "write_policy": write_policy, "db": data / "factory.db"}
    get_settings.cache_clear()


@pytest.fixture
def seeded(web_env) -> dict:
    import seed_demo

    conn = open_database(web_env["db"])
    seed_demo.seed(conn)
    conn.close()
    return web_env


def make_client(env: dict, **features: bool) -> TestClient:
    from factory.web.app import create_app

    env["write_policy"](**features)
    app = create_app(db_path=env["db"], policy_path=env["policy_path"])
    return TestClient(app)


@pytest.fixture
def client(seeded) -> Iterator[TestClient]:
    with make_client(seeded) as c:
        yield c


@pytest.fixture
def make(seeded):
    """Factory for clients with chosen feature flags."""
    clients: list[TestClient] = []

    def build(**features: bool) -> TestClient:
        c = make_client(seeded, **features)
        c.__enter__()
        clients.append(c)
        return c

    yield build
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def conn(seeded) -> Iterator:
    c = open_database(seeded["db"])
    yield c
    c.close()
