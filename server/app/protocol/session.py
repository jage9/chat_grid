"""Authentication, reconnect and media session wire contracts."""

from __future__ import annotations

from typing import Literal
from pydantic import Field
from .common import BasePacket

LIVEKIT_UNAVAILABLE_MESSAGE = "Voice is unavailable on this grid."


class AuthRegisterPacket(BasePacket):
    """Request a new account using the grid authentication policy."""

    type: Literal["auth_register"]
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)
    email: str | None = Field(default=None, max_length=320)


class AuthLoginPacket(BasePacket):
    """Authenticate explicit credentials for a browser session."""

    type: Literal["auth_login"]
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class AuthResumePacket(BasePacket):
    """Resume a session using its saved opaque credential."""

    type: Literal["auth_resume"]
    sessionToken: str = Field(min_length=1, max_length=512)


class AuthReconnectPacket(BasePacket):
    """Reconnect using a short-lived session credential."""

    type: Literal["auth_reconnect"]
    reconnectToken: str = Field(min_length=1, max_length=512)


class AuthLogoutPacket(BasePacket):
    """End the current authenticated session."""

    type: Literal["auth_logout"]


class WelcomeReadyPacket(BasePacket):
    """Confirm that the browser installed its welcome projection."""

    type: Literal["welcome_ready"]


class LiveKitTokenRequestPacket(BasePacket):
    """Request fresh voice credentials for the current authenticated session."""

    type: Literal["livekit_token_request"]


class AuthRequiredPacket(BasePacket):
    """Offer the authentication policy and grid branding."""

    type: Literal["auth_required"]
    message: str
    authPolicy: dict | None = None
    gridName: str | None = None
    welcomeMessage: str | None = None
    serverVersion: str | None = None
    expectedClientRevision: str | None = None


class AuthResultPacket(BasePacket):
    """Report authentication acceptance or denial and optional credentials."""

    type: Literal["auth_result"]
    ok: bool
    message: str
    clearResumeHint: bool | None = None
    sessionToken: str | None = None
    reconnectToken: str | None = None
    username: str | None = None
    role: str | None = None
    voiceSendAllowed: bool | None = None
    adminMenuActions: list[dict[str, str]] | None = None
    nickname: str | None = None
    authPolicy: dict | None = None


class SessionReplacedPacket(BasePacket):
    """Terminal notification after another password login replaces this connection."""

    type: Literal["session_replaced"] = "session_replaced"
    message: str = "You were signed out because this account logged in elsewhere."


class LiveKitTokenPacket(BasePacket):
    """Short-lived LiveKit credentials for one authenticated browser session."""

    type: Literal["livekit_token"]
    token: str
    url: str


class LiveKitUnavailablePacket(BasePacket):
    """Tell an authenticated client that this grid has no voice service configured."""

    type: Literal["livekit_unavailable"] = "livekit_unavailable"
    message: str = LIVEKIT_UNAVAILABLE_MESSAGE
