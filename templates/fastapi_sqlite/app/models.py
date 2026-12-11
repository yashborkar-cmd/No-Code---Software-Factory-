"""Pydantic models for requests and responses."""

from __future__ import annotations

from pydantic import BaseModel


class Health(BaseModel):
    status: str
