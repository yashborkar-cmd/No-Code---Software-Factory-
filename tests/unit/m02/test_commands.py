"""T02-02: python and node profiles; command resolution and package manager choice."""

import json
from pathlib import Path

import pytest

from factory.core.errors import ConfigError, SandboxError
from factory.sandbox.commands import (
    CommandBuilder,
    Target,
    choose_package_manager,
    image_for,
    pick_version,
    resolve_asgi_app,
    resolve_entry,
)

DOCKER = Target(work="/work", out="/out", pathsep=":", shell="sh")
CMD = Target(work="C:\\ws", out="C:\\out", pathsep=";", shell="cmd")


def _node_repo(root: Path, scripts: dict | None = None, deps: dict | None = None,
               lockfile: str | None = None, **extra) -> Path:
    data = {"name": "app", "scripts": scripts or {}, "devDependencies": deps or {}, **extra}
    (root / "package.json").write_text(json.dumps(data), encoding="utf-8")
    if lockfile:
        (root / lockfile).write_text("", encoding="utf-8")
    return root


@pytest.mark.parametrize(("lockfile", "expected"), [
    ("pnpm-lock.yaml", "pnpm install --frozen-lockfile --ignore-scripts"),
    ("yarn.lock", "yarn install --frozen-lockfile --ignore-scripts"),
    ("package-lock.json", "npm ci --ignore-scripts"),
    (None, "npm install --ignore-scripts"),
])
def test_node_package_manager_by_lockfile(registry, tmp_path, lockfile, expected):
    _node_repo(tmp_path, lockfile=lockfile)
    pm = choose_package_manager(registry.get("node"), tmp_path)
    assert expected in pm.install
    assert "--ignore-scripts" in CommandBuilder(registry.get("node"), tmp_path, DOCKER).install()


def test_python_install_uses_requirements_and_binary_only(registry, tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    install = CommandBuilder(registry.get("python"), tmp_path, DOCKER).install()
    assert "-r requirements.txt" in install
    assert "--only-binary=:all:" in install
    assert "--target /work/.factory/deps" in install


def test_python_without_requirements_installs_nothing(registry, tmp_path):
    (tmp_path / "main.py").write_text("", encoding="utf-8")
    assert CommandBuilder(registry.get("python"), tmp_path, DOCKER).install() is None


def test_python_test_command_and_junit(registry, tmp_path):
    builder = CommandBuilder(registry.get("python"), tmp_path, DOCKER)
    test = builder.test()
    assert test.command.startswith("python -m pytest")
    assert "--junitxml=/out/junit.xml" in test.command
    assert test.junit_glob == "junit.xml"
    assert builder.env()["PYTHONPATH"] == "/work/.factory/deps:/work"


def test_python_env_uses_host_pathsep(registry, tmp_path):
    env = CommandBuilder(registry.get("python"), tmp_path, CMD).env()
    assert env["PYTHONPATH"] == "C:\\ws/.factory/deps;C:\\ws"


def test_test_ids_are_quoted(registry, tmp_path):
    test = CommandBuilder(registry.get("python"), tmp_path, DOCKER).test(
        ["tests.test_a::test_x[1 2]", "tests/test_b.py; rm -rf /"])
    assert test.command.endswith("-k 'test_x or tests/test_b.py; rm -rf /'")
    node = tmp_path / "node"
    node.mkdir()
    _node_repo(node, scripts={"test": "node --test"})
    test = CommandBuilder(registry.get("node"), node, DOCKER).test(["test::a; rm -rf /"])
    assert test.command.endswith("--test-name-pattern='a; rm -rf /'")


@pytest.mark.parametrize(("language", "junit_id", "expected"), [
    ("python", "tests.test_leave::test_ac_2_overlap[case-1]", "test_ac_2_overlap"),
    ("python", "tests/test_leave.py::test_ac_1", "test_ac_1"),
    ("python", "test_plain", "test_plain"),
    ("node", "test::AC-2 overlapping leaves", "AC-2 overlapping leaves"),
])
def test_report_ids_map_to_runner_ids(registry, tmp_path, language, junit_id, expected):
    assert CommandBuilder(registry.get(language), tmp_path, DOCKER).runner_id(junit_id) == \
        expected


@pytest.mark.parametrize(("language", "junit_id", "expected"), [
    ("java", "com.acme.LeaveTest::AC_2_x", "com.acme.LeaveTest#AC_2_x"),
    ("csharp", "Leave.Tests.LeaveTests::AC_2_X", "Leave.Tests.LeaveTests.AC_2_X"),
])
def test_report_ids_map_for_flagged_languages(all_flags_registry, tmp_path, language,
                                              junit_id, expected):
    builder = CommandBuilder(all_flags_registry.get(language), tmp_path, DOCKER)
    assert builder.runner_id(junit_id) == expected


def test_test_ids_quoted_for_cmd(registry, tmp_path):
    test = CommandBuilder(registry.get("python"), tmp_path, CMD).test(["a b"])
    assert '"a b"' in test.command


def test_test_id_with_newline_rejected(registry, tmp_path):
    with pytest.raises(SandboxError):
        CommandBuilder(registry.get("python"), tmp_path, DOCKER).test(["a\nb"])


def test_contract_filter(registry, tmp_path):
    test = CommandBuilder(registry.get("python"), tmp_path, DOCKER).test(contract=True)
    assert "-k contract" in test.command


def test_node_script_test_with_node_test_runner(registry, tmp_path):
    _node_repo(tmp_path, scripts={"test": "node --test"}, lockfile="package-lock.json")
    test = CommandBuilder(registry.get("node"), tmp_path, DOCKER).test()
    assert test.command.startswith("npm run test -- ")
    assert "--test-reporter=junit" in test.command
    assert "--test-reporter-destination=/out/junit.xml" in test.command
    assert test.junit_glob == "junit.xml"


def test_node_jest_junit_variant(registry, tmp_path):
    _node_repo(tmp_path, scripts={"test": "jest"}, deps={"jest": "1", "jest-junit": "1"},
               lockfile="yarn.lock")
    test = CommandBuilder(registry.get("node"), tmp_path, DOCKER).test()
    assert test.command.startswith("yarn run test ")
    assert "--reporters=jest-junit" in test.command
    assert test.env["JEST_JUNIT_OUTPUT_DIR"] == "/out"


def test_node_jest_without_reporter_has_no_junit(registry, tmp_path):
    _node_repo(tmp_path, scripts={"test": "jest"}, deps={"jest": "1"})
    test = CommandBuilder(registry.get("node"), tmp_path, DOCKER).test()
    assert test.junit_glob is None
    assert "jest-junit" not in test.command


def test_node_without_test_script_has_no_test(registry, tmp_path):
    _node_repo(tmp_path, scripts={})
    assert CommandBuilder(registry.get("node"), tmp_path, DOCKER).test() is None


def test_node_compile_uses_entry(registry, tmp_path):
    _node_repo(tmp_path, main="server.js")
    (tmp_path / "server.js").write_text("", encoding="utf-8")
    assert CommandBuilder(registry.get("node"), tmp_path, DOCKER).compile() == \
        "node --check server.js"


def test_node_compile_typescript_variant(registry, tmp_path):
    _node_repo(tmp_path)
    (tmp_path / "tsconfig.json").write_text("{}", encoding="utf-8")
    assert "tsc --noEmit" in CommandBuilder(registry.get("node"), tmp_path, DOCKER).compile()


def test_node_compile_skipped_without_entry(registry, tmp_path):
    _node_repo(tmp_path)
    assert CommandBuilder(registry.get("node"), tmp_path, DOCKER).compile() is None


def test_resolve_entry_fallbacks(tmp_path):
    _node_repo(tmp_path)
    assert resolve_entry(tmp_path) is None
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "index.js").write_text("", encoding="utf-8")
    assert resolve_entry(tmp_path) == "src/index.js"


def test_resolve_entry_refuses_escaping_main(tmp_path):
    _node_repo(tmp_path, main="../../etc/passwd")
    assert resolve_entry(tmp_path) is None


def test_resolve_asgi_app(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n",
                                              encoding="utf-8")
    assert resolve_asgi_app(tmp_path) == "app.main:app"


def test_python_start_command(registry, tmp_path):
    (tmp_path / "main.py").write_text("import fastapi\napi = fastapi.FastAPI()\n",
                                      encoding="utf-8")
    start = CommandBuilder(registry.get("python"), tmp_path, DOCKER).start(8000)
    assert start == "python -m uvicorn main:api --host 0.0.0.0 --port 8000"


def test_node_start_uses_start_script(registry, tmp_path):
    _node_repo(tmp_path, scripts={"start": "node server.js"})
    assert CommandBuilder(registry.get("node"), tmp_path, DOCKER).start(3000) == \
        "npm run start --"


@pytest.mark.parametrize(("files", "expected"), [
    ({".nvmrc": "v18.17.0\n"}, "18"),
    ({"package.json": json.dumps({"engines": {"node": ">=16 <21"}})}, "16"),
    ({"package.json": "{}"}, None),
])
def test_node_version_pick(registry, tmp_path, files, expected):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert pick_version(registry.get("node"), tmp_path) == expected


def test_image_for_uses_version(registry, tmp_path):
    (tmp_path / ".python-version").write_text("3.11.4\n", encoding="utf-8")
    assert image_for(registry.get("python"), tmp_path) == "python:3.11-slim"
    (tmp_path / ".python-version").write_text("3.11; rm -rf /\n", encoding="utf-8")
    assert image_for(registry.get("python"), tmp_path) == "python:3.11-slim"


def test_image_default_without_version(registry, tmp_path):
    assert image_for(registry.get("node"), tmp_path) == "node:20-bookworm-slim"


def test_unknown_placeholder_is_config_error(registry, tmp_path):
    profile = registry.get("python").model_copy(update={"test": "pytest {nope}"})
    with pytest.raises(ConfigError):
        CommandBuilder(profile, tmp_path, DOCKER).test()


def test_lint_command(registry, tmp_path):
    assert CommandBuilder(registry.get("python"), tmp_path, DOCKER).lint().startswith("ruff")
    assert CommandBuilder(registry.get("node"), tmp_path, DOCKER).lint() is None
