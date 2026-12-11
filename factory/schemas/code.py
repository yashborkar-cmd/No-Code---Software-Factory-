"""Code change contracts produced by the Developer agent."""

from __future__ import annotations

from pydantic import field_validator

from factory.core.paths import is_safe_relative
from factory.schemas.common import StrictModel


def _relative(value: str) -> str:
    if not is_safe_relative(value):
        raise ValueError(f"path must be a clean relative path: {value!r}")
    return value.replace("\\", "/")


class FileBlock(StrictModel):
    path: str
    content: str

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        return _relative(value)


class EditBlock(StrictModel):
    path: str
    search: str
    replace: str

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        return _relative(value)


class CodeChange(StrictModel):
    files: list[FileBlock]
    edits: list[EditBlock]
    handoff_note: str
