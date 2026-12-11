"""Effects packet and data contracts."""

from __future__ import annotations

from pydantic import Field, FiniteFloat
from typing import Literal
from .audio import EffectStage
from .common import BasePacket, EffectRow


class EffectEditorPacket(BasePacket):
    """Inspect a chain or operate on a row from its current revision."""

    type: Literal["effect_editor"]
    requestId: str = Field(max_length=100)
    target: Literal[
        "item",
        "ambiance",
        "voice",
        "platform",
        "region",
        "elevator",
        "elevator_outside",
        "elevator_stops",
    ]
    targetId: str = Field(default="", max_length=128)
    page: str = Field(default="chain", max_length=20)
    action: str = Field(default="", max_length=40)
    value: FiniteFloat | None = None
    # A text row's typed value, such as an elevator stop's name.
    text: str | None = Field(default=None, max_length=200)
    revision: str = Field(default="", max_length=128)
    voice: list[EffectStage] = Field(default_factory=list, max_length=12)


class EffectEditorResultPacket(BasePacket):
    """Current authorized effect chain and ordered actions, including denial replies."""

    type: Literal["effect_editor_result"] = "effect_editor_result"
    requestId: str
    ok: bool
    message: str
    page: str
    # The list row to select, after an entry action sent from the list.
    selectedId: str | None = None
    title: str
    revision: str
    chain: list[EffectStage]
    rows: list[EffectRow]
