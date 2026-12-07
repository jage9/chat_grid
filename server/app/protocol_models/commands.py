"""Commands packet and data contracts."""

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, Field, StrictInt
from .common import BasePacket, BuilderField, CommandAccess, MenuAction, TextCommand


class CommandMenuRequestPacket(BasePacket):
    """Request current command rows for this client's supported semantic actions."""

    type: Literal["command_menu"]
    requestId: str = Field(min_length=1, max_length=128)
    supportedIds: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        max_length=100
    )
    localFacts: dict[str, bool] = Field(default_factory=dict, max_length=8)


class CommandTextRequestPacket(BasePacket):
    """Request the current text field for an offered grid command."""

    type: Literal["command_text_request"]
    requestId: str = Field(min_length=1, max_length=128)
    commandId: TextCommand
    targetId: str | None = Field(default=None, min_length=1, max_length=128)


class CommandTextPrompt(BaseModel):
    """Presentation and draft constraints supplied at the time of opening."""

    title: str
    label: str
    initial: str
    maxLength: int
    submitLabel: str


class CommandTextResultPacket(BasePacket):
    """Correlated prompt or the grid's current denial."""

    type: Literal["command_text_result"] = "command_text_result"
    requestId: str
    commandId: TextCommand
    ok: bool
    prompt: CommandTextPrompt | None = None
    message: str | None = None


class CommandAccessPacket(BasePacket):
    """Replace the session's normal command grants after an ownership change."""

    type: Literal["command_access"] = "command_access"
    commandAccess: CommandAccess


class CommandMenuResultPacket(BasePacket):
    """Ordered current command descriptions projected by the grid."""

    type: Literal["command_menu_result"] = "command_menu_result"
    requestId: str
    actions: list[MenuAction]


class GridSettingsPacket(BasePacket):
    """Inspect or submit one field in the live grid settings editor."""

    type: Literal["grid_settings"]
    requestId: str = Field(min_length=1, max_length=128)
    action: Literal["inspect", "set"]
    field: str | None = Field(default=None, max_length=80)
    value: str | None = Field(default=None, max_length=2000)
    expectedRevision: StrictInt | None = Field(default=None, ge=0)


class GridSettingsResultPacket(BasePacket):
    """Current editable settings or a denial for a matching request."""

    type: Literal["grid_settings_result"] = "grid_settings_result"
    requestId: str
    action: Literal["inspect", "set"]
    ok: bool
    message: str
    revision: int | None = None
    fields: list[BuilderField] = Field(default_factory=list)
    values: dict[str, str] = Field(default_factory=dict)
