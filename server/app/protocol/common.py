"""Shared validated packet envelope."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class BasePacket(BaseModel):
    """Validated wire envelope shared by domain packets."""

    model_config = ConfigDict(extra="ignore")
    type: str
