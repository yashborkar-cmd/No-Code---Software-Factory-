"""T02-10: install step with cache, proxy or open-network fallback (no Docker)."""

from pathlib import Path

import pytest

from factory.sandbox.broker import DockerBroker
from factory.sandbox.commands import Target
from factory.sandbox.install import Installer, cache_volume_name, install_key
from factory.sandbox.runners.base import RunResult, RunSpec
from factory.sandbox.runners.docker_runner import DockerRunner


class FakeRunner:
    def __init__(self, isolation="docker", code=0, network="open"):
        self.isolation = isolation
        self.code = code
        self.network = network
        self.specs: list[RunSpec] = []

    def target(self, workspace: Path, out_dir: Path) -> Target:
        return Target(work="/work", out="/out", pathsep=":", shell="sh")

    def run(self, spec, workspace, out_dir):
        self.specs.append(spec)
        return RunResult(exit_code=self.code, output="installed", duration_s=1.0,
                         network=self.network)


@pytest.fixture
def py_ws(tmp_path):
    ws = tmp_path / "work"
    ws.mkdir()
    (ws / "requirements.txt").write_text("six==1.16.0\n", encoding="utf-8")
    return ws


def test_install_runs_with_cache_volume_and_proxy_request(registry, py_ws):
    runner = FakeRunner()
    result = Installer(runner).install(py_ws, registry.get("python"), py_ws.parent / "out",
                                       project_id="p1", labels={"factory.run": "r1"})
    assert result.ran and result.ok and result.network == "open"
    [spec] = runner.specs
    assert spec.install and spec.network == "proxy"
    assert spec.cache_volume == cache_volume_name("p1", "python") == "factory-cache-p1-python"
    assert spec.cache_dir == "/root/.cache/pip"
    assert spec.labels == {"factory.project": "p1", "factory.run": "r1"}
    assert "--only-binary=:all:" in spec.command


def test_install_is_cached_by_lockfile_hash(registry, py_ws):
    runner = FakeRunner()
    installer = Installer(runner)
    out = py_ws.parent / "out"
    installer.install(py_ws, registry.get("python"), out)
    again = installer.install(py_ws, registry.get("python"), out)
    assert again.cached and not again.ran and again.network == "open"
    assert len(runner.specs) == 1
    (py_ws / "requirements.txt").write_text("six==1.17.0\n", encoding="utf-8")
    changed = installer.install(py_ws, registry.get("python"), out)
    assert changed.ran and len(runner.specs) == 2


def test_failed_install_is_not_cached(registry, py_ws):
    runner = FakeRunner(code=1)
    installer = Installer(runner)
    out = py_ws.parent / "out"
    assert not installer.install(py_ws, registry.get("python"), out).ok
    assert installer.install(py_ws, registry.get("python"), out).ran


def test_nothing_to_install(registry, tmp_path):
    runner = FakeRunner()
    result = Installer(runner).install(tmp_path, registry.get("python"), tmp_path / "out")
    assert not result.ran and result.network is None and runner.specs == []


def test_subprocess_fallback_skips_host_install_by_default(registry, py_ws):
    runner = FakeRunner(isolation="subprocess")
    result = Installer(runner).install(py_ws, registry.get("python"), py_ws.parent / "out")
    assert not result.ran and result.network is None and runner.specs == []
    allowed = Installer(runner, allow_host_install=True).install(
        py_ws, registry.get("python"), py_ws.parent / "out")
    assert allowed.ran


def test_install_key_depends_on_lockfile_and_command(registry, py_ws):
    profile = registry.get("python")
    a = install_key(profile, py_ws, "cmd")
    assert a == install_key(profile, py_ws, "cmd")
    assert a != install_key(profile, py_ws, "other")


class FakeBroker(DockerBroker):
    def __init__(self, networks):
        super().__init__(client=object())
        self.networks = networks

    def network_exists(self, name):
        return name in self.networks


def test_install_network_prefers_proxy(tmp_path):
    spec = RunSpec(command="pip install", image="python:3.12-slim", network="proxy",
                   install=True, cache_volume="v", cache_dir="/root/.cache/pip")
    runner = DockerRunner(FakeBroker({"factory-egress"}))
    config, network = runner._config(spec, tmp_path, tmp_path / "out")
    assert network == "proxy" and config.network == "factory-egress"
    assert config.volumes == {"v": "/root/.cache/pip"}
    assert config.labels["factory.kind"] == "install"


def test_install_network_falls_back_to_open(tmp_path):
    spec = RunSpec(command="pip install", image="python:3.12-slim", network="proxy",
                   install=True)
    config, network = DockerRunner(FakeBroker(set()))._config(spec, tmp_path, tmp_path / "out")
    assert network == "open" and config.network == "bridge"
    assert config.read_only is False and config.cap_drop == ["ALL"]


def test_check_steps_never_get_a_network(tmp_path):
    spec = RunSpec(command="pytest", image="python:3.12-slim", network="open")
    config, network = DockerRunner(FakeBroker({"factory-egress"}))._config(
        spec, tmp_path, tmp_path / "out")
    assert network == "none" and config.network == "none" and config.read_only


def test_install_key_covers_manifests(all_flags_registry, tmp_path):
    csharp = all_flags_registry.get("csharp")
    (tmp_path / "App.csproj").write_text("<Project/>", encoding="utf-8")
    before = install_key(csharp, tmp_path, "dotnet restore")
    (tmp_path / "App.csproj").write_text("<Project><ItemGroup/></Project>", encoding="utf-8")
    assert install_key(csharp, tmp_path, "dotnet restore") != before
