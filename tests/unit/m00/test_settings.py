"""T00-05 / AC-M00-04: settings from environment and .env; secrets never shown."""

from pathlib import Path

import pytest

from factory.core.settings import Settings

FAKE_KEY = "sk-test-FAKE0123456789abcdefFAKE"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_PROVIDER", "LLM_API_KEY", "GITHUB_TOKEN", "FACTORY_DATA_DIR",
                 "FACTORY_WORKSPACES_DIR", "FACTORY_ALLOWED_ROOTS", "AUTH_MODE"):
        monkeypatch.delenv(name, raising=False)


def test_ac_m00_04_defaults() -> None:
    s = Settings(_env_file=None)
    assert s.llm_provider == "mock"
    assert s.llm_api_key is None
    assert s.github_token is None
    assert s.factory_data_dir == Path("./data")
    assert s.factory_workspaces_dir == Path("./workspaces")
    assert s.allowed_roots == []
    assert s.auth_mode == "none"


def test_ac_m00_04_reads_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "competition")
    monkeypatch.setenv("LLM_API_KEY", FAKE_KEY)
    monkeypatch.setenv("FACTORY_ALLOWED_ROOTS", f"{tmp_path / 'a'};{tmp_path / 'b'}")
    s = Settings(_env_file=None)
    assert s.llm_provider == "competition"
    assert s.llm_api_key is not None
    assert s.llm_api_key.get_secret_value() == FAKE_KEY
    assert s.allowed_roots == [tmp_path / "a", tmp_path / "b"]


def test_ac_m00_04_reads_dotenv(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"LLM_API_KEY={FAKE_KEY}\nAUTH_MODE=none\n", encoding="utf-8")
    s = Settings(_env_file=env_file)
    assert s.llm_api_key is not None
    assert s.llm_api_key.get_secret_value() == FAKE_KEY


def test_ac_m00_04_key_not_in_repr_or_dump(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", FAKE_KEY)
    s = Settings(_env_file=None)
    assert FAKE_KEY not in repr(s)
    assert FAKE_KEY not in str(s)
    assert FAKE_KEY not in s.model_dump_json()
    assert FAKE_KEY not in repr(s.model_dump())


def test_ac_m00_04_key_not_in_validation_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", FAKE_KEY)
    monkeypatch.setenv("AUTH_MODE", "invalid-mode")
    with pytest.raises(Exception) as info:
        Settings(_env_file=None)
    assert FAKE_KEY not in str(info.value)
    assert FAKE_KEY not in repr(info.value)


def test_secret_values_lists_only_set_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", FAKE_KEY)
    s = Settings(_env_file=None)
    assert s.secret_values() == [FAKE_KEY]


def test_the_shipped_env_example_loads_with_every_empty_variable_unset(tmp_path: Path) -> None:
    """`.env.example` lists optional variables with no value (for example the SMTP port,
    an integer); copying it to `.env` must not break start-up."""
    root = Path(__file__).resolve().parents[3]
    env_file = tmp_path / ".env"
    env_file.write_text((root / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    s = Settings(_env_file=env_file)
    assert s.llm_provider == "mock"
    assert s.alert_email_smtp_port is None and s.slack_webhook_url is None
    assert s.llm_api_key is None and s.github_token is None
