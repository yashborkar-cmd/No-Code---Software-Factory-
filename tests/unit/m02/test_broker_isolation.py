"""Only factory/sandbox/broker.py may talk to Docker; a missing daemon is SandboxUnavailable."""

import ast

import pytest

from factory.core.errors import SandboxError, SandboxUnavailable
from factory.sandbox.broker import ContainerConfig, DockerBroker, _check_labels

from .conftest import REPO_ROOT


def test_only_broker_imports_docker():
    offenders = []
    for path in (REPO_ROOT / "factory").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(n == "docker" or n.startswith("docker.") for n in names):
                offenders.append(path.relative_to(REPO_ROOT).as_posix())
    assert sorted(set(offenders)) == ["factory/sandbox/broker.py"]


def test_unreachable_daemon_is_sandbox_unavailable():
    broker = DockerBroker(base_url="tcp://127.0.0.1:1", timeout_s=2)
    with pytest.raises(SandboxUnavailable):
        broker.ping()
    assert broker.available() is False


def test_labels_must_be_factory_labels():
    with pytest.raises(SandboxError):
        _check_labels({"factory.kind": "test", "other": "x"})
    with pytest.raises(SandboxError):
        _check_labels({"factory.run": "r"})
    _check_labels({"factory.kind": "test", "factory.run": "r"})


def test_default_container_config_is_strict():
    config = ContainerConfig(image="i", command=["true"], labels={"factory.kind": "test"})
    assert config.network == "none" and config.read_only and config.cap_drop == ["ALL"]
    assert config.pids_limit == 256 and config.mem_limit_mb == 1024
    assert config.user == "1000:1000"


def test_remove_is_idempotent_when_removal_in_progress():
    class Container:
        def remove(self, **kwargs):
            import docker.errors

            raise docker.errors.APIError(
                'Conflict ("removal of container x is already in progress")')

    class Containers:
        def get(self, container_id):
            return Container()

    class Client:
        containers = Containers()

    DockerBroker(client=Client()).remove("x")      # no error
