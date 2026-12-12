"""T08-04 and T08-05 (AC-M08-01, AC-M08-02, AC-M08-03): the compose file is parsed and
checked; the proxy is exercised for real in the docker-marked tests (network needed)."""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
SOCKET = "docker.sock"
ALLOWLIST = [ln.strip() for ln in
             (ROOT / "docker/egress-proxy/allowlist.txt").read_text().splitlines() if ln.strip()]
SPEC_HOSTS = {"registry.npmjs.org", "pypi.org", "files.pythonhosted.org",
              "repo.maven.apache.org", "repo1.maven.org", "api.nuget.org", "github.com",
              "objects.githubusercontent.com"}


def mounts_of(service: dict) -> list[str]:
    return [str(v) for v in service.get("volumes", [])]


def networks_of(service: dict) -> set[str]:
    nets = service.get("networks", [])
    return set(nets) if isinstance(nets, (list, dict)) else set()


def test_the_five_services_exist_with_the_specified_commands():
    assert set(SERVICES) == {"web", "worker", "broker", "reaper", "egress-proxy"}
    assert SERVICES["web"]["command"][:3] == ["python", "-m", "factory.web"]
    assert SERVICES["worker"]["command"] == ["python", "-m", "factory.orchestration.worker"]
    assert SERVICES["broker"]["command"][:3] == ["python", "-m", "factory.sandbox.broker"]
    assert SERVICES["reaper"]["command"] == ["python", "-m", "factory.sandbox.reaper"]
    for name in ("web", "worker", "broker", "reaper"):       # one image for all four
        assert SERVICES[name]["image"] == "factory:latest"
        assert SERVICES[name]["build"]["dockerfile"] == "docker/factory.Dockerfile"


def test_ac_m08_02_only_the_broker_has_the_docker_socket():
    holders = [name for name, svc in SERVICES.items()
               if any(SOCKET in m for m in mounts_of(svc))]
    assert holders == ["broker"]
    for name, svc in SERVICES.items():
        assert not svc.get("privileged"), name
        assert svc.get("pid") != "host" and svc.get("network_mode") != "host", name
        assert "DOCKER_HOST" not in (svc.get("environment") or {}), name


def test_ac_m08_02_the_reaper_has_no_volumes_and_talks_to_the_broker():
    assert SERVICES["reaper"]["volumes"] == []
    assert SERVICES["reaper"]["environment"]["FACTORY_BROKER_URL"] == "http://broker:8765"
    assert SERVICES["worker"]["environment"]["FACTORY_BROKER_URL"] == "http://broker:8765"


def test_every_service_drops_capabilities_and_blocks_privilege_escalation():
    for name, svc in SERVICES.items():
        assert svc["cap_drop"] == ["ALL"], name
        assert svc.get("cap_add", []) == ([] if name != "broker" else ["DAC_OVERRIDE"]), name
        assert "no-new-privileges:true" in svc["security_opt"], name


def test_only_web_publishes_a_port_and_only_on_loopback():
    for name, svc in SERVICES.items():
        ports = svc.get("ports", [])
        if name == "web":
            assert ports == ["127.0.0.1:8000:8000"]
        else:
            assert ports == [], name


def test_data_and_workspaces_volumes_are_shared_at_the_same_paths():
    for name in ("worker", "broker"):
        mounts = mounts_of(SERVICES[name])
        assert "factory-data:/data" in mounts and "factory-workspaces:/workspaces" in mounts
    assert set(COMPOSE["volumes"]) == {"factory-data", "factory-workspaces"}
    assert SERVICES["broker"]["environment"]["FACTORY_VOLUME_MAP"] == (
        "/workspaces=factory-workspaces;/data=factory-data")        # the names resolve in Docker
    for volume in COMPOSE["volumes"].values():
        assert volume["name"] in {"factory-data", "factory-workspaces"}


def test_the_egress_network_is_internal_and_only_the_proxy_bridges_it():
    nets = COMPOSE["networks"]
    assert nets["sandbox-egress"]["internal"] is True
    assert nets["sandbox-egress"]["name"] == "factory-egress"     # DockerRunner's PROXY_NETWORK
    from factory.sandbox.runners.docker_runner import PROXY_NETWORK

    assert PROXY_NETWORK == "factory-egress"
    on_egress = [n for n, s in SERVICES.items() if "sandbox-egress" in networks_of(s)]
    assert on_egress == ["egress-proxy"]
    assert networks_of(SERVICES["egress-proxy"]) == {"factory", "sandbox-egress"}
    assert networks_of(SERVICES["egress-proxy"]) >= {"factory"}      # outbound for the proxy
    assert "egress-proxy" in SERVICES["egress-proxy"]["networks"]["sandbox-egress"]["aliases"]
    for name in ("web", "worker", "broker", "reaper"):
        assert networks_of(SERVICES[name]) == {"factory"}, name


def test_web_and_broker_have_health_checks_and_the_stack_waits_for_them():
    for name in ("web", "broker"):
        assert SERVICES[name]["healthcheck"]["test"][0] == "CMD"
    assert SERVICES["worker"]["depends_on"]["broker"]["condition"] == "service_healthy"
    assert SERVICES["web"]["depends_on"]["broker"]["condition"] == "service_healthy"
    assert SERVICES["reaper"]["depends_on"]["broker"]["condition"] == "service_healthy"


def test_environment_comes_from_env_and_holds_no_secret_or_provider():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8").lower()
    assert {"path": ".env", "required": False} in SERVICES["web"]["env_file"]
    for word in ("api_key", "token", "openai", "anthropic", "password"):
        assert word not in text
    assert SERVICES["worker"]["environment"]["FACTORY_DATA_DIR"] == "/data"


# ---- the egress proxy: allowlist file ---------------------------------------------------------

def test_the_allowlist_is_exactly_the_registries_in_the_specification():
    hosts = {entry.removeprefix("^").removesuffix("$").replace("\\.", ".") for entry in ALLOWLIST}
    assert hosts == SPEC_HOSTS
    assert all(entry.startswith("^") and entry.endswith("$") for entry in ALLOWLIST)


def test_the_proxy_denies_by_default_and_allows_only_web_ports():
    conf = (ROOT / "docker/egress-proxy/tinyproxy.conf").read_text(encoding="utf-8")
    assert "FilterDefaultDeny Yes" in conf and 'Filter "/etc/tinyproxy/allowlist.txt"' in conf
    assert "ConnectPort 443" in conf and "ConnectPort 22" not in conf


# ---- the proxy for real ------------------------------------------------------------------------

def docker(*args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def docker_ready() -> bool:
    return shutil.which("docker") is not None and docker("info", timeout=30).returncode == 0


@pytest.fixture(scope="module")
def proxy():
    if not docker_ready():
        pytest.skip("Docker daemon not available (docker-marked test)")
    tag = f"factory-egress-proxy-test:{uuid.uuid4().hex[:8]}"
    internal, outer = f"fx-int-{uuid.uuid4().hex[:6]}", f"fx-out-{uuid.uuid4().hex[:6]}"
    name = f"fx-proxy-{uuid.uuid4().hex[:6]}"
    built = docker("build", "-t", tag, str(ROOT / "docker/egress-proxy"), timeout=600)
    assert built.returncode == 0, built.stderr
    docker("network", "create", "--internal", internal)
    docker("network", "create", outer)
    started = docker("run", "-d", "--name", name, "--network", outer, "--cap-drop", "ALL",
                     tag)
    assert started.returncode == 0, started.stderr
    docker("network", "connect", "--alias", "egress-proxy", internal, name)
    time.sleep(2)
    yield internal
    docker("rm", "-f", name)
    docker("network", "rm", internal, outer)
    docker("rmi", "-f", tag)


def fetch(network: str, url: str, *, use_proxy: bool = True) -> str:
    """Fetch `url` from a throwaway Python container on `network`: prints its status code, or
    the error class when the request fails. urllib speaks CONNECT through HTTPS_PROXY."""
    script = ("import urllib.request as u\n"
              "try:\n"
              f"    print('STATUS', u.urlopen({url!r}, timeout=25).status)\n"
              "except Exception as e:\n"
              "    print('ERROR', type(e).__name__)\n")
    env = ["-e", "HTTPS_PROXY=http://egress-proxy:3128"] if use_proxy else []
    result = docker("run", "--rm", "--network", network, "--cap-drop", "ALL", *env,
                    "python:3.12-slim", "python", "-c", script)
    return result.stdout.strip() + result.stderr.strip()


@pytest.mark.docker
@pytest.mark.network
def test_ac_m08_03_an_allowlisted_registry_is_reachable_through_the_proxy(proxy):
    assert "STATUS 200" in fetch(proxy, "https://pypi.org/simple/")


@pytest.mark.docker
@pytest.mark.network
def test_ac_m08_03_a_host_off_the_allowlist_is_refused(proxy):
    assert "STATUS" not in fetch(proxy, "https://example.com/")


@pytest.mark.docker
def test_ac_m08_03_without_the_proxy_the_internal_network_has_no_way_out(proxy):
    assert "STATUS" not in fetch(proxy, "https://pypi.org/simple/", use_proxy=False)
