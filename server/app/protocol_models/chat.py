"""Chat packet and data contracts."""

from __future__ import annotations

from ..names import CHAT_COMPOSE_MAX_LENGTH, CHAT_MESSAGE_MAX_LENGTH
from pydantic import Field
from typing import Literal
from .common import BasePacket


class ChatMessagePacket(BasePacket):
    """Internal public delivery after canonical compose parsing."""

    type: Literal["chat_message"]
    message: str = Field(min_length=1, max_length=CHAT_MESSAGE_MAX_LENGTH)


class ChatSubmitPacket(BasePacket):
    """Submit raw compose text for server-owned command parsing and delivery."""

    type: Literal["chat_submit"]
    requestId: str = Field(min_length=1, max_length=128)
    message: str = Field(max_length=CHAT_COMPOSE_MAX_LENGTH)
    privateOnly: bool = False
    targetId: str | None = Field(default=None, min_length=1, max_length=128)


class ChatSubmitResultPacket(BasePacket):
    """Correlate delivery or an actionable compose error with its original draft."""

    type: Literal["chat_submit_result"] = "chat_submit_result"
    requestId: str
    ok: bool
    message: str = ""
    private: bool = False
    action: bool = False


class PrivateMessagePacket(BasePacket):
    """Internal private delivery after canonical compose parsing."""

    type: Literal["private_message"]
    targetId: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=CHAT_MESSAGE_MAX_LENGTH)


class BroadcastChatMessagePacket(BasePacket):
    type: Literal["chat_message"]
    message: str
    senderId: str | None = None
    senderNickname: str | None = None
    system: bool = False
    sound: Literal["notify"] | None = None
    action: bool = False


class PrivateMessageDeliveryPacket(BasePacket):
    """Deliver one private line to its sender or intended recipient."""

    type: Literal["private_message"]
    direction: Literal["incoming", "outgoing"]
    peerNickname: str
    message: str
