"""T02-13: previews start, pass health checks, respect the limit and expire (AC-M02-11)."""

import shutil
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from factory.core.policy import load_policy
from factory.sandbox.preview import PreviewManager
from factory.sandbox.profiles import LanguageRegistry

from .conftest import CONFIG_DIR, make_profile

pytestmark = pytest.mark.docker


@pytest.fixture
def manager(broker):
    policy = load_policy(CONFIG_DIR / "policy.yaml")
    policy = policy.model_copy(update={
        "concurrency": policy.concurrency.model_copy(update={"max_previews": 1})})
    manager = PreviewManager(broker, LanguageRegistry(CONFIG_DIR, policy.features), policy)
    yield manager
    for container in broker.list(labels={"factory.run": "r-preview"}, kind="preview"):
        manager.stop(container.labels["factory.preview_id"], container_id=container.id)


def _copy(fixtures_dir, tmp_path, name):
    target = tmp_path / name
    shutil.copytree(fixtures_dir / "previews" / name, target)
    return target


@pytest.mark.parametrize(("name", "language"), [("fastapi_app", "python"),
                                                ("express_app", "node")])
def test_ac_m02_11_preview_starts_and_is_healthy(manager, broker, fixtures_dir, tmp_path,
                                                 name, language):
    ws = _copy(fixtures_dir, tmp_path, name)
    handle = manager.start(ws, make_profile(language, project_id="m02test"), "r-preview")
    assert handle.url.startswith("http://127.0.0.1:")
    assert handle.expires_at > datetime.now(UTC) + timedelta(minutes=10)
    assert httpx.get(handle.url + "/health", timeout=5).json() == {"status": "ok"}
    [info] = broker.list(labels={"factory.preview_id": handle.id}, kind="preview")
    assert info.labels["factory.run"] == "r-preview"
    inspect = broker.inspect(handle.container_id)
    assert inspect["HostConfig"]["CapDrop"] == ["ALL"]
    assert inspect["HostConfig"]["PidsLimit"] == 256
    bindings = inspect["HostConfig"]["PortBindings"]
    assert all(b["HostIp"] == "127.0.0.1" for v in bindings.values() for b in v)
    manager.stop(handle.id)
    assert broker.list(labels={"factory.preview_id": handle.id}) == []


def test_ac_m02_11_oldest_preview_stopped_at_limit_and_ttl(manager, broker, fixtures_dir,
                                                           tmp_path):
    ws = _copy(fixtures_dir, tmp_path, "fastapi_app")
    profile = make_profile("python", project_id="m02test")
    first = manager.start(ws, profile, "r-preview")
    second = manager.start(ws, profile, "r-preview")       # max_previews = 1
    assert broker.list(labels={"factory.preview_id": first.id}) == []
    assert [c.labels["factory.preview_id"] for c in manager.alive()] == [second.id]
    assert manager.expired() == []
    stopped = manager.stop_expired(now=second.expires_at + timedelta(seconds=1))
    assert stopped == [second.id]
    assert manager.alive() == []


def test_ac_m02_11_unhealthy_preview_raises_with_logs(manager, broker, tmp_path):
    from factory.core.errors import SandboxError

    (tmp_path / "main.py").write_text(
        "import sys\nprint('booting'); sys.stdout.flush()\nraise SystemExit('crash on start')\n"
        "app = FastAPI()\n", encoding="utf-8")
    with pytest.raises(SandboxError, match="health check"):
        manager.start(tmp_path, make_profile("python", project_id="m02test"), "r-preview")
    assert manager.alive() == []
