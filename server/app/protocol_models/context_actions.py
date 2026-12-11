"""Shared context-action packets and executor contracts."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from .common import BasePacket


class InteractionAction(BaseModel):
    """Opaque action data echoed unchanged by presentation clients."""

    id: str = Field(min_length=1, max_length=128)
    data: dict[str, str] = Field(default_factory=dict, max_length=16)


class ClientActionExecutor(BaseModel):
    """An explicitly supported device or specialized action adapter."""

    kind: Literal["client"] = "client"
    adapter: str = Field(min_length=1, max_length=96)
    data: dict[str, str] | None = Field(default=None, max_length=16)


class InteractionActionExecutor(BaseModel):
    """A server-authored opaque action for the shared interaction renderer."""

    kind: Literal["interaction"] = "interaction"
    action: InteractionAction
    restoreMenuOnCancel: bool = False
    pendingMessage: str | None = Field(default=None, max_length=160)


ContextActionExecutor = Annotated[
    ClientActionExecutor | InteractionActionExecutor, Field(discriminator="kind")
]


class ContextActionDescriptor(BaseModel):
    """One currently offered action in a context menu."""

    id: str
    label: str
    tooltip: str
    executor: ContextActionExecutor


class ContextActionsRequest(BasePacket):
    """Request current context actions for one stable target identity."""

    type: Literal["context_actions"]
    requestId: str = Field(min_length=1, max_length=128)
    targetKind: Literal["user"]
    targetId: str = Field(min_length=1, max_length=128)


class ContextActionsResultPacket(BasePacket):
    """Correlated action projection for the requested context target."""

    type: Literal["context_actions_result"] = "context_actions_result"
    requestId: str
    targetKind: Literal["user"]
    targetId: str
    actions: list[ContextActionDescriptor] = Field(default_factory=list)
    defaultActionId: str | None = None
    defaultDenial: str | None = None


class ContextActionPacket(BasePacket):
    """Apply a server-validated action from a context menu."""

    type: Literal["context_action"]
    requestId: str = Field(min_length=1, max_length=128)
    targetKind: Literal["user", "builder"]
    targetId: str = Field(min_length=1, max_length=128)
    action: InteractionAction


class ContextActionReadout(BaseModel):
    """A titled, ordered read-only report supplied by an action."""

    title: str
    lines: list[str]


class ContextActionResultPacket(BasePacket):
    """Correlated acceptance or refusal for one context action."""

    type: Literal["context_action_result"] = "context_action_result"
    requestId: str
    targetKind: Literal["user", "builder"]
    targetId: str
    ok: bool
    message: str = ""
    next: ClientActionExecutor | None = None
    readout: ContextActionReadout | None = None
