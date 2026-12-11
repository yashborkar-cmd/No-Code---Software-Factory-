"""T00-07 / AC-M00-03: policy loads, hot-reloads, keeps last-known-good."""

import logging
import os
import shutil
from pathlib import Path

import pytest
import yaml

from factory.core.errors import ConfigError
from factory.core.policy import Policy, PolicyStore, load_policy

REAL_POLICY = Path(__file__).resolve().parents[3] / "config" / "policy.yaml"


@pytest.fixture
def policy_file(tmp_path: Path) -> Path:
    path = tmp_path / "policy.yaml"
    shutil.copy(REAL_POLICY, path)
    return path


def bump_mtime(path: Path) -> None:
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))


def test_ac_m00_03_loads_real_policy() -> None:
    policy = load_policy(REAL_POLICY)
    assert isinstance(policy, Policy)
    assert policy.retries.fix_loop_max == 2
    assert policy.budgets.for_preset("lean").max_cost_usd is None
    assert policy.features.bisect is False


def test_ac_m00_03_valid_edit_picked_up(policy_file: Path) -> None:
    store = PolicyStore(policy_file, check_interval_s=0)
    assert store.get().concurrency.max_tasks_per_epic == 3
    data = yaml.safe_load(policy_file.read_text(encoding="utf-8"))
    data["concurrency"]["max_tasks_per_epic"] = 5
    policy_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    bump_mtime(policy_file)
    assert store.get().concurrency.max_tasks_per_epic == 5


def test_ac_m00_03_invalid_edit_keeps_last_valid(policy_file: Path,
                                                 caplog: pytest.LogCaptureFixture) -> None:
    store = PolicyStore(policy_file, check_interval_s=0)
    before = store.get()
    policy_file.write_text("budgets: [this is: not valid\n", encoding="utf-8")
    bump_mtime(policy_file)
    with caplog.at_level(logging.ERROR, logger="factory.core.policy"):
        after = store.get()
    assert after is before
    assert any("reload failed" in r.getMessage() for r in caplog.records)


def test_ac_m00_03_schema_violation_keeps_last_valid(policy_file: Path,
                                                     caplog: pytest.LogCaptureFixture) -> None:
    store = PolicyStore(policy_file, check_interval_s=0)
    before = store.get()
    data = yaml.safe_load(policy_file.read_text(encoding="utf-8"))
    data["alerts"]["pass_rate_threshold"] = 5
    policy_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    bump_mtime(policy_file)
    with caplog.at_level(logging.ERROR, logger="factory.core.policy"):
        assert store.get() is before
    assert caplog.records


def test_unknown_section_rejected(policy_file: Path) -> None:
    data = yaml.safe_load(policy_file.read_text(encoding="utf-8"))
    data["unexpected"] = {}
    policy_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_policy(policy_file)


def test_missing_route_rejected(policy_file: Path) -> None:
    data = yaml.safe_load(policy_file.read_text(encoding="utf-8"))
    del data["routes"]["bug_fix"]
    policy_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_policy(policy_file)


def test_first_load_must_succeed(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        PolicyStore(tmp_path / "missing.yaml")


def test_reload_checked_at_most_once_per_interval(policy_file: Path) -> None:
    store = PolicyStore(policy_file, check_interval_s=3600)
    data = yaml.safe_load(policy_file.read_text(encoding="utf-8"))
    data["concurrency"]["max_tasks_per_epic"] = 7
    policy_file.write_text(yaml.safe_dump(data), encoding="utf-8")
    bump_mtime(policy_file)
    assert store.get().concurrency.max_tasks_per_epic == 3
