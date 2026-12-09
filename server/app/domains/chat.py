"""Chat, private messages, chat commands and nickname changes for live sessions."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
import logging
import os
import re
import signal
import time

from ..version import ReleaseVersions, describe_release
from ..world_events import WorldEvent, WorldEvents
from ..auth_service import AuthService
from ..chat_submission import parse_chat_submission
from ..client import UNNAMED_NICKNAME, ClientConnection, RateLimitName
from ..delivery import Delivery
from ..names import nickname_key, normalize_nickname
from ..packet_handlers import PacketHandlers
from ..runtime_tasks import cancel_and_join
from ..protocol_models.chat import (
    BroadcastChatMessagePacket,
    ChatSubmitPacket,
    ChatSubmitResultPacket,
    PrivateMessageDeliveryPacket,
)
from ..protocol_models.player import (
    BroadcastNicknamePacket,
    NicknameResultPacket,
    UpdateNicknamePacket,
)

LOGGER = logging.getLogger("chgrid.server")

CHAT_RATE_LIMIT_MESSAGE = "You are sending messages too quickly. Please wait a moment."
REBOOT_DELAY_SECONDS = 5


@dataclass(frozen=True)
class ChatServices:
    """The live state chat reads and the effects it may cause."""

    auth: AuthService
    delivery: Delivery
    roster: Callable[[], Iterable[ClientConnection]]
    reserved: Callable[[], Iterable[ClientConnection]]
    has_permission: Callable[[ClientConnection, str], bool]
    consume: Callable[[ClientConnection, RateLimitName], bool]
    release: Callable[[], ReleaseVersions]
    motd: Callable[[], str]
    events: WorldEvents


def format_duration(total_seconds: int) -> str:
    """Format a duration as compact text such as ``1h 2m 3s``."""
    seconds = max(0, int(total_seconds))
    days, remainder = divmod(seconds, 24 * 60 * 60)
    hours, remainder = divmod(remainder, 60 * 60)
    minutes, secs = divmod(remainder, 60)
    parts = [
        f"{value}{unit}"
        for value, unit in ((days, "d"), (hours, "h"), (minutes, "m"))
        if value
    ]
    if secs or not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)


def _system(message: str) -> BroadcastChatMessagePacket:
    return BroadcastChatMessagePacket(type="chat_message", message=message, system=True)


class ChatDomain:
    """Own compose submissions, chat commands, private delivery and nicknames.

    The entry point has already checked the session and taken the world gate;
    every request still rechecks the sender's permission when it is applied.
    """

    def __init__(self, services: ChatServices) -> None:
        self.services = services
        self.started_at = time.monotonic()
        self._reboot: asyncio.Task[None] | None = None

    def register(self, handlers: PacketHandlers) -> None:
        """Declare the chat and nickname requests this domain answers."""
        handlers.register(ChatSubmitPacket, self.submit, owner="chat")
        handlers.register(UpdateNicknamePacket, self.rename, owner="chat")

    # Nicknames

    def nickname_taken(
        self, nickname: str, exclude_client_id: str | None = None
    ) -> bool:
        """Check live and admitting sessions using the canonical lookup key."""
        wanted = nickname_key(nickname)
        return any(
            not other.revoked
            and other.id != exclude_client_id
            and nickname_key(other.nickname) == wanted
            for other in self.services.reserved()
        )

    async def rename(
        self, client: ClientConnection, packet: UpdateNicknamePacket
    ) -> None:
        """Accept a nickname change, or the first nickname after login."""
        delivery = self.services.delivery

        async def answer(
            accepted: bool, requested: str, reason: str | None = None
        ) -> None:
            await delivery.send(
                client,
                NicknameResultPacket(
                    type="nickname_result",
                    accepted=accepted,
                    requestedNickname=requested,
                    effectiveNickname=client.nickname,
                    **({"reason": reason} if reason else {}),
                ),
            )

        if not self.services.has_permission(client, "profile.update_nickname"):
            await answer(False, packet.nickname, "Not authorized to change nickname.")
            return
        try:
            requested = normalize_nickname(packet.nickname)
        except ValueError as exc:
            await answer(False, packet.nickname, str(exc))
            return
        if self.nickname_taken(requested, exclude_client_id=client.id):
            await answer(False, requested, "Nickname already in use.")
            return
        old = client.nickname
        if requested == old:
            await answer(True, requested)
            return
        client.nickname = requested
        if client.user_id:
            self.services.auth.set_last_nickname(client.user_id, requested)
        first = old == UNNAMED_NICKNAME
        if first:
            LOGGER.info("user login id=%s nickname=%s", client.id, requested)
        else:
            LOGGER.info(
                "nickname change id=%s old=%s new=%s", client.id, old, requested
            )
        await answer(True, requested)
        await delivery.broadcast(
            BroadcastNicknamePacket(
                type="update_nickname", id=client.id, nickname=requested
            ),
            exclude=client,
        )
        await delivery.broadcast(
            _system(
                f"{requested} has logged in."
                if first
                else f"{old} is now known as {requested}."
            ),
            exclude=client,
        )
        await delivery.send(
            client,
            _system(
                f"Welcome. Logged in as {requested}."
                if first
                else f"You are now known as {requested}."
            ),
        )

    # Compose submissions

    async def submit(self, client: ClientConnection, packet: ChatSubmitPacket) -> None:
        """Parse, resolve and deliver one compose request, then answer its draft."""
        result = ChatSubmitResultPacket(requestId=packet.requestId, ok=False)
        try:
            if not self.services.has_permission(client, "chat.send"):
                raise ValueError("You are not allowed to send chat messages.")
            if not self.services.consume(client, "chat"):
                raise ValueError(CHAT_RATE_LIMIT_MESSAGE)
            submission = parse_chat_submission(
                packet.message,
                private_only=packet.privateOnly,
                target_id=packet.targetId,
            )
            result.private = submission.private
            if submission.private:
                target_id = submission.target_id
                if submission.nickname is not None:
                    recipient, error = self._named_recipient(
                        client, submission.nickname
                    )
                    if recipient is None:
                        raise ValueError(error)
                    target_id = recipient.id
                if target_id is None:
                    raise ValueError("Choose a recipient.")
                await self._send_private(client, target_id, submission.message)
            else:
                result.action = bool(
                    re.match(r"^/me(?:\s|$)", submission.message, re.IGNORECASE)
                )
                if not await self._command(client, submission.message):
                    await self.services.delivery.broadcast(
                        BroadcastChatMessagePacket(
                            type="chat_message",
                            message=submission.message,
                            senderId=client.id,
                            senderNickname=client.nickname,
                            system=False,
                        )
                    )
                    # Accepted ordinary public chat, once; commands and /me are not.
                    await self.services.events.publish(
                        WorldEvent("public_chat", client.id, text=submission.message)
                    )
            result.ok = True
        except ValueError as exc:
            result.message = str(exc)
        await self.services.delivery.send(client, result)

    # Private messages

    def private_recipient(
        self, client: ClientConnection, target_id: str
    ) -> tuple[ClientConnection | None, str | None]:
        """Resolve a live direct-message target when a compose opens and again on send."""
        recipient = next(
            (peer for peer in self.services.roster() if peer.id == target_id), None
        )
        if recipient is client:
            return None, "Choose another person to send a private message."
        if recipient is None or not _reachable(recipient):
            return None, "That person is no longer connected."
        return recipient, None

    def _named_recipient(
        self, client: ClientConnection, nickname: str
    ) -> tuple[ClientConnection | None, str]:
        """Match one full current nickname using the shared canonical name rules."""
        try:
            wanted = nickname_key(normalize_nickname(nickname))
        except ValueError as exc:
            return None, str(exc)
        matches = [
            peer
            for peer in self.services.roster()
            if _reachable(peer) and nickname_key(peer.nickname) == wanted
        ]
        if not matches:
            return None, "That user is not online."
        if len(matches) > 1:
            return None, "More than one user has that nickname."
        if matches[0] is client:
            return None, "Choose another person to send a private message."
        return matches[0], ""

    async def _send_private(
        self, client: ClientConnection, target_id: str, message: str
    ) -> None:
        """Deliver to the recipient first; echo to the sender only once it arrived."""
        recipient, rejection = self.private_recipient(client, target_id)
        if recipient is None:
            raise ValueError(rejection)
        delivered = await self.services.delivery.try_send(
            recipient,
            PrivateMessageDeliveryPacket(
                type="private_message",
                direction="incoming",
                peerNickname=client.nickname,
                message=message,
            ),
        )
        if not delivered:
            raise ValueError("That person could not receive your private message.")
        await self.services.delivery.send(
            client,
            PrivateMessageDeliveryPacket(
                type="private_message",
                direction="outgoing",
                peerNickname=recipient.nickname,
                message=message,
            ),
        )

    # Slash commands

    def uptime(self) -> str:
        """Return how long this server process has been running."""
        return format_duration(int(time.monotonic() - self.started_at))

    def schedule_reboot(self, requested_by: str, message: str) -> bool:
        """Schedule one delayed reboot; return False when one is already pending."""
        if self._reboot is not None and not self._reboot.done():
            return False
        self._reboot = asyncio.create_task(
            self._reboot_after_delay(requested_by, message)
        )
        return True

    def cancel_reboot(self) -> Awaitable[None]:
        """Cancel a pending reboot during shutdown and wait for it to finish."""
        task, self._reboot = self._reboot, None
        return cancel_and_join((task,) if task is not None else ())

    async def _reboot_after_delay(self, requested_by: str, message: str) -> None:
        """Wait, then stop the process so its supervisor restarts it."""
        try:
            await asyncio.sleep(REBOOT_DELAY_SECONDS)
        except asyncio.CancelledError:
            return
        LOGGER.warning(
            "server reboot requested by=%s message=%s", requested_by, message
        )
        os.kill(os.getpid(), signal.SIGTERM)

    async def _command(self, client: ClientConnection, message: str) -> bool:
        """Answer a slash command; return False for ordinary chat."""
        if not message.startswith("/"):
            return False
        services = self.services
        token, separator, remainder = message[1:].partition(" ")
        command = token.casefold()
        if command == "me":
            if not separator or remainder == "":
                await services.delivery.send(client, _system("Usage: /me <action>"))
                return True
            await services.delivery.broadcast(
                BroadcastChatMessagePacket(
                    type="chat_message",
                    message=f"{client.nickname} {remainder}",
                    senderId=client.id,
                    senderNickname=client.nickname,
                    system=False,
                    action=True,
                )
            )
            return True
        replies = {
            "up": lambda: f"Server uptime: {self.uptime()}",
            "version": lambda: describe_release(services.release()),
            "motd": lambda: services.motd() or "No message of the day is set.",
        }
        if command in replies:
            await services.delivery.send(client, _system(replies[command]()))
            return True
        if command != "reboot":
            await services.delivery.send(client, _system(f"Unknown command: /{token}"))
            return True
        if not services.has_permission(client, "server.allow_reboot"):
            await services.delivery.send(
                client, _system("Not authorized to reboot server.")
            )
            return True
        reason = remainder if separator else ""
        if not self.schedule_reboot(client.username or client.nickname, reason):
            await services.delivery.send(
                client, _system("Server reboot already in progress.")
            )
            return True
        announcement = f"Server rebooting in {REBOOT_DELAY_SECONDS} seconds."
        await services.delivery.broadcast(
            _system(f"{announcement} {reason}" if reason else announcement)
        )
        return True


def _reachable(peer: ClientConnection) -> bool:
    return peer.authenticated and peer.world_ready and not peer.revoked
