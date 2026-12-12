"""Environment settings (pydantic-settings). Secrets are SecretStr and never shown."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process settings read from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        # `.env.example` lists every variable, most of them empty: an empty value is "not set"
        env_ignore_empty=True,
    )

    llm_provider: str = "mock"
    llm_api_key: SecretStr | None = None
    github_token: SecretStr | None = None

    factory_data_dir: Path = Path("./data")
    factory_workspaces_dir: Path = Path("./workspaces")
    factory_config_dir: Path = Path("./config")
    factory_allowed_roots: str = ""
    # Compose: the worker and reaper talk to the sandbox broker over HTTP (M08)
    factory_broker_url: str | None = None

    auth_mode: Literal["none", "potato"] = "none"

    slack_webhook_url: SecretStr | None = None
    alert_email_to: str | None = None
    alert_email_from: str | None = None
    alert_email_smtp_host: str | None = None
    alert_email_smtp_port: int | None = None
    alert_email_smtp_user: str | None = None
    alert_email_smtp_password: SecretStr | None = None

    database_url_readonly: SecretStr | None = None

    @property
    def allowed_roots(self) -> list[Path]:
        """Extra folders local projects may be read from (`;`-separated)."""
        return [Path(p.strip()) for p in self.factory_allowed_roots.split(";") if p.strip()]

    @property
    def db_path(self) -> Path:
        return self.factory_data_dir / "factory.db"

    def secret_values(self) -> list[str]:
        """Raw values of every secret setting that is set (for the redactor only)."""
        values: list[str] = []
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, SecretStr) and value.get_secret_value():
                values.append(value.get_secret_value())
        return values


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings, read once."""
    return Settings()
