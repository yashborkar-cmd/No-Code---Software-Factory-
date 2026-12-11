"""T07-03 (AC-M07-07): new apps get README, Dockerfile, compose file and a CI workflow."""

from __future__ import annotations

import shutil

import yaml

from factory.delivery.deploy_files import write_deploy_files
from factory.onboarding.sources import TEMPLATE_DIR

from .conftest import write


def test_ac_m07_07_new_app_gets_all_deployment_files(tmp_path):
    main = tmp_path / "main"
    write(main, "app/main.py", "x = 1\n")
    write(main, "requirements.txt", "fastapi\n")
    created = write_deploy_files(main, "Notes App")
    assert {"README.md", "Dockerfile", "compose.yml", ".github/workflows/ci.yml"} <= set(created)
    for name in created:
        assert (main / name).is_file()
    assert "Notes App" in (main / "README.md").read_text()
    assert "/docs" in (main / "README.md").read_text()


def test_compose_and_ci_are_valid_yaml(tmp_path):
    main = tmp_path / "main"
    write(main, "requirements.txt", "fastapi\n")
    write_deploy_files(main, "Notes App")
    compose = yaml.safe_load((main / "compose.yml").read_text())
    assert compose["services"]["app"]["build"] == "."
    assert "8000:8000" in compose["services"]["app"]["ports"]
    ci = yaml.safe_load((main / ".github/workflows/ci.yml").read_text())
    steps = ci["jobs"]["test"]["steps"]
    assert any("pytest" in str(s.get("run", "")) for s in steps)
    assert (main / "Dockerfile").read_text().startswith("FROM python")


def test_existing_files_are_kept_and_rerun_is_a_no_op(tmp_path):
    main = tmp_path / "main"
    shutil.copytree(TEMPLATE_DIR, main)
    readme = (main / "README.md").read_text()
    dockerfile = (main / "Dockerfile").read_text()
    created = write_deploy_files(main, "Anything")
    assert "README.md" not in created and "Dockerfile" not in created
    assert (main / "README.md").read_text() == readme
    assert (main / "Dockerfile").read_text() == dockerfile
    assert {"compose.yml", ".github/workflows/ci.yml"} <= set(created)
    assert write_deploy_files(main, "Anything") == []


def test_no_dependency_file_means_no_install_step_failure(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    created = write_deploy_files(main, "Empty")
    assert "compose.yml" in created
