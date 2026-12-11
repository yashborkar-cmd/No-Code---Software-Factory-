"""`config/models.yaml`: model tiers, context windows and (optional) prices."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import Field, ValidationError, model_validator

from factory.core.errors import ConfigError
from factory.schemas.common import StrictModel


class ModelInfo(StrictModel):
    provider: str
    context_window: int | None = None
    price_in_per_mtok: float | None = Field(default=None, ge=0)
    price_out_per_mtok: float | None = Field(default=None, ge=0)


class ModelsConfig(StrictModel):
    tiers: dict[str, str]
    models: dict[str, ModelInfo] = {}

    @model_validator(mode="after")
    def _tiers(self) -> ModelsConfig:
        missing = {"cheap", "strong"} - set(self.tiers)
        if missing:
            raise ValueError(f"tiers missing: {sorted(missing)}")
        return self

    @property
    def default_model(self) -> str:
        """The model used when routing is off: the cheap tier."""
        return self.tiers["cheap"]

    def tier_model(self, tier: str) -> str:
        try:
            return self.tiers[tier]
        except KeyError as exc:
            raise ConfigError(f"unknown model tier: {tier}") from exc

    def info(self, model: str) -> ModelInfo | None:
        return self.models.get(model)


def load_models(path: Path) -> ModelsConfig:
    """Read and validate `models.yaml`. Raises ConfigError."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read models config {path}: {exc}") from exc
    try:
        return ModelsConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"invalid models config {path}: {exc}") from exc
