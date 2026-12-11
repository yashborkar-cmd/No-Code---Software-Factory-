"""T02-10: a real install in Docker, then cached (needs network for PyPI)."""

import pytest

from factory.core.policy import Features
from factory.sandbox.install import Installer
from factory.sandbox.profiles import LanguageRegistry
from factory.sandbox.runners.base import RunSpec
from factory.sandbox.runners.docker_runner import DockerRunner

from .conftest import CONFIG_DIR

pytestmark = pytest.mark.docker


def test_python_install_open_network_then_cached(broker, tmp_path):
    ws = tmp_path / "work"
    ws.mkdir()
    (ws / "requirements.txt").write_text("six==1.16.0\n", encoding="utf-8")
    runner = DockerRunner(broker)
    profile = LanguageRegistry(CONFIG_DIR, Features()).get("python")
    installer = Installer(runner)
    result = installer.install(ws, profile, tmp_path / "out", project_id="m02test")
    assert result.ok, result.output
    assert result.network == "open"          # no allowlist proxy network in this setup
    assert (ws / ".factory" / "deps" / "six.py").is_file()
    assert installer.install(ws, profile, tmp_path / "out", project_id="m02test").cached
    # The installed package is importable from a no-network test container.
    check = runner.run(RunSpec(command="python -c 'import six; print(six.__version__)'",
                               image=profile.image,
                               env={"PYTHONPATH": "/work/.factory/deps:/work"}),
                       ws, tmp_path / "out")
    assert check.output.strip() == "1.16.0"
