"""M08 runtime support in the sandbox: named-volume mounts for sandbox containers started
from inside the broker container, the egress proxy environment for install steps, the
broker's `/reap` endpoint and the reaper that calls it."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from factory.sandbox.broker import ContainerConfig, DockerBroker, parse_volume_map
from factory.sandbox.profiles import LanguageRegistry
from factory.sandbox.reaper import remote_loop
from factory.sandbox.runners.base import RunSpec
from factory.sandbox.runners.docker_runner import DockerRunner, proxy_env
from factory.sandbox.service.app import create_app
from factory.sandbox.service.client import BrokerClient

from .conftest import CONFIG_DIR
from .test_broker_service import FakeSandbox


class FakeContainers:
    def __init__(self):
        self.kwargs = None

    def run(self, image, **kwargs):
        self.kwargs = kwargs
        return type("C", (), {"id": "c1"})()


class FakeImages:
    def get(self, name):
        return object()


class FakeClient:
    def __init__(self):
        self.containers = FakeContainers()
        self.images = FakeImages()


def start(volume_map, mounts):
    client = FakeClient()
    broker = DockerBroker(client=client, volume_map=volume_map)
    broker.start(ContainerConfig(image="alpine:3.20", command=["true"],
                                 labels={"factory.kind": "test"}, mounts=mounts))
    return client.containers.kwargs


def test_volume_map_parsing():
    assert parse_volume_map("/workspaces=factory-workspaces;/data=factory-data") == {
        "/workspaces": "factory-workspaces", "/data": "factory-data"}
    assert parse_volume_map(None) == {} and parse_volume_map("garbage") == {}


def test_mapped_paths_become_named_volume_mounts_with_a_subpath():
    kwargs = start({"/workspaces": "factory-workspaces", "/data": "factory-data"},
                   {"/workspaces/p1/runs/r1/main": "/work", "/data/sandbox/out/x": "/out"})
    assert not kwargs.get("volumes")                       # no host path is bind-mounted
    by_target = {m["Target"]: m for m in kwargs["mounts"]}
    assert by_target["/work"]["Source"] == "factory-workspaces"
    assert by_target["/work"]["VolumeOptions"]["Subpath"] == "p1/runs/r1/main"
    assert by_target["/out"]["Source"] == "factory-data"
    assert by_target["/out"]["VolumeOptions"]["Subpath"] == "sandbox/out/x"
    assert all(m["Type"] == "volume" for m in by_target.values())


def test_unmapped_paths_stay_host_bind_mounts(tmp_path):
    kwargs = start({"/workspaces": "factory-workspaces"}, {str(tmp_path): "/work"})
    assert str(tmp_path.resolve()) in kwargs["volumes"] and not kwargs.get("mounts")


def test_a_path_that_only_shares_a_prefix_is_not_mapped(tmp_path):
    kwargs = start({"/workspaces": "v"}, {"/workspaces-other/x": "/work"})
    assert kwargs.get("volumes") and not kwargs.get("mounts")


# ---- egress proxy -----------------------------------------------------------------------------

def test_ac_m08_03_install_steps_are_pointed_at_the_proxy(monkeypatch):
    monkeypatch.delenv("FACTORY_EGRESS_PROXY", raising=False)
    env = proxy_env()
    assert env["HTTPS_PROXY"] == "http://egress-proxy:3128" == env["http_proxy"]
    monkeypatch.setenv("FACTORY_EGRESS_PROXY", "http://proxy.test:8888")
    assert proxy_env()["HTTP_PROXY"] == "http://proxy.test:8888"


class NetworkBroker:
    def network_exists(self, name):
        return True


def test_install_container_gets_proxy_env_but_test_container_gets_no_network(tmp_path):
    runner = DockerRunner(NetworkBroker())
    install, network = runner._config(
        RunSpec(command="pip install x", image="python:3.12-slim", install=True,
                network="proxy"), tmp_path, tmp_path)
    assert network == "proxy" and install.network == "factory-egress"
    assert install.env["HTTPS_PROXY"].startswith("http://egress-proxy")
    test, network = runner._config(RunSpec(command="pytest", image="python:3.12-slim"),
                                   tmp_path, tmp_path)
    assert network == "none" and test.network == "none" and "HTTPS_PROXY" not in test.env


# ---- /reap and the compose reaper ---------------------------------------------------------------

class FakeReaper:
    def __init__(self):
        self.calls = 0

    def reap(self):
        from factory.sandbox.reaper import ReapReport

        self.calls += 1
        return ReapReport(containers_removed=["c1"])


def test_reap_endpoint_runs_one_pass_and_needs_no_caller_input(tmp_path):
    registry = LanguageRegistry(CONFIG_DIR)
    reaper = FakeReaper()
    app = create_app(FakeSandbox(registry), tmp_path, reaper)
    body = TestClient(app).post("/reap").json()
    assert body["containers_removed"] == ["c1"] and reaper.calls == 1
    plain = TestClient(create_app(FakeSandbox(registry), tmp_path)).post("/reap")
    assert plain.status_code == 501


def test_remote_reaper_calls_the_broker_and_survives_a_failed_pass(tmp_path):
    calls = []
    stop = threading.Event()

    class Client:
        def reap(self):
            calls.append(1)
            if len(calls) == 1:
                raise ConnectionError("broker restarting")
            stop.set()
            return {}

    remote_loop(Client(), stop, interval_s=0)
    assert len(calls) == 2


def test_broker_client_has_a_reap_call(tmp_path):
    import httpx

    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={"containers_removed": []})

    client = BrokerClient("http://broker", tmp_path,
                          http=httpx.Client(base_url="http://broker",
                                            transport=httpx.MockTransport(handler)))
    assert client.reap() == {"containers_removed": []}
    assert seen == [("POST", "/reap")]
    assert isinstance(tmp_path, Path)


def test_build_deps_uses_the_broker_when_a_url_is_configured(tmp_path, monkeypatch):
    from factory.core.settings import get_settings
    from factory.orchestration.deps import build_deps

    monkeypatch.setenv("FACTORY_BROKER_URL", "http://broker:8765")
    monkeypatch.setenv("FACTORY_CONFIG_DIR", str(CONFIG_DIR))
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FACTORY_WORKSPACES_DIR", str(tmp_path / "ws"))
    get_settings.cache_clear()
    deps = build_deps()
    try:
        assert isinstance(deps.sandbox, BrokerClient)
    finally:
        deps.conn.close()
        get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _reset_settings():
    from factory.core.settings import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ---- smoke tests from inside the broker container -----------------------------------------------

def test_smoke_connects_through_the_configured_host_but_only_for_localhost_urls(monkeypatch):
    from factory.core.errors import SandboxError
    from factory.sandbox.smoke import _check_url, connect_base

    monkeypatch.delenv("FACTORY_PREVIEW_CONNECT_HOST", raising=False)
    assert connect_base("http://127.0.0.1:18080") == "http://127.0.0.1:18080"
    monkeypatch.setenv("FACTORY_PREVIEW_CONNECT_HOST", "host.docker.internal")
    assert connect_base(_check_url("http://127.0.0.1:18080/")) == (
        "http://host.docker.internal:18080")
    with pytest.raises(SandboxError):                       # the localhost-only rule still holds
        _check_url("http://example.com:18080")


def test_preview_health_check_connects_through_the_configured_host(monkeypatch):
    """Inside the compose broker the preview is published on the Docker host, not on the
    broker's own 127.0.0.1."""
    import httpx

    from factory.core.policy import load_policy
    from factory.sandbox import preview as preview_module
    from factory.sandbox.preview import PreviewManager

    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200)

    real_client = httpx.Client
    monkeypatch.setattr(preview_module.httpx, "Client", lambda **kw: real_client(
        transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setenv("FACTORY_PREVIEW_CONNECT_HOST", "host.docker.internal")

    class Broker:
        def status(self, container_id):
            return "running", None, False

    manager = PreviewManager(Broker(), LanguageRegistry(CONFIG_DIR),
                             load_policy(CONFIG_DIR / "policy.yaml"))
    manager._wait_healthy("c1", "http://127.0.0.1:18080", ["/health"])
    assert seen == ["http://host.docker.internal:18080/health"]
