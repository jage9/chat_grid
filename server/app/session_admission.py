"""Login, session replacement and world admission for one websocket connection.

A connection authenticates with a password, a registration, a saved session
or a reconnect token. ``SessionAdmission`` throttles failed attempts, claims
the session under the exclusive world gate, retires any older connection for
the same account, sends the version preflight and, once the client reports
it is ready, admits it to the world and announces it.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field, replace
import logging
import random
import time
from typing import Any

from websockets.asyncio.server import ServerConnection
from websockets.protocol import State

from .acoustic_zones import client_acoustic_zone_id, client_position_packet
from .auth_service import AuthError, AuthService, AuthSession, VerifiedLogin
from .client import ClientConnection
from .delivery import Delivery
from .movement import FACING_DEGREES
from .names import NICKNAME_MAX_LENGTH, normalize_nickname, normalize_username
from .platform_service import PlatformService
from .version import ReleaseVersions
from .protocol_models.envelope import ClientPacket
from .protocol_models.session import (
    AuthLoginPacket,
    AuthLogoutPacket,
    AuthReconnectPacket,
    AuthRegisterPacket,
    AuthRequiredPacket,
    AuthResultPacket,
    AuthResumePacket,
    RemoteUser,
    SessionReplacedPacket,
    WelcomePacket,
)
from .protocol_models.chat import BroadcastChatMessagePacket
from .protocol_models.player import BroadcastNicknamePacket
from .world_gate import WorldMutationGate

LOGGER = logging.getLogger("chgrid.server")
SYSTEM_RANDOM = random.SystemRandom()

AUTH_HASH_MAX_CONCURRENCY = 8
AUTH_RATE_LIMIT_WINDOW_S = 30.0
AUTH_RATE_LIMIT_PER_IP = 20
AUTH_RATE_LIMIT_PER_IDENTITY = 8
AUTH_FAILURE_JITTER_MIN_MS = 0.02
AUTH_FAILURE_JITTER_MAX_MS = 0.08
AUTH_LOGIN_FAILURE_MESSAGE = "We couldn't log you in. Check your details and try again."
AUTH_RESUME_FAILURE_MESSAGE = "We couldn't restore your session. Please log in again."

CREDENTIAL_PACKETS = (
    AuthLoginPacket,
    AuthRegisterPacket,
    AuthResumePacket,
    AuthReconnectPacket,
)


@dataclass(frozen=True)
class AdmissionServices:
    """Server state admission reads and the effects it may cause.

    Callables look up the server when called, so a replaced clock or
    permission check still applies.
    """

    auth: AuthService
    delivery: Delivery
    gate: WorldMutationGate
    platforms: PlatformService
    clients: Callable[[], MutableMapping[ServerConnection, ClientConnection]]
    authenticated: Callable[[], MutableMapping[ServerConnection, ClientConnection]]
    now_ms: Callable[[], int]
    client_ip: Callable[[ClientConnection], str]
    auth_policy: Callable[[], Any]
    branding: Callable[[], tuple[str, str, ReleaseVersions, str]]
    """Grid name, welcome message, server version and instance id."""
    nickname_taken: Callable[[str, str], bool]
    refresh_permissions: Callable[[ClientConnection], object]
    has_permission: Callable[[ClientConnection, str], bool]
    admin_menu_actions: Callable[[ClientConnection], list[dict[str, str]]]
    revoke_media: Callable[[ClientConnection], None]
    persist_position: Callable[..., None]
    persist_last_seen: Callable[..., None]
    world_snapshot: Callable[[ClientConnection], WelcomePacket]
    bind_inventory: Callable[[ClientConnection], tuple[str, ...]]
    publish_inventory: Callable[[ClientConnection, tuple[str, ...]], Awaitable[None]]
    expire_doors: Callable[[], Awaitable[None]]
    connected: Callable[[ClientConnection], Awaitable[None]]
    send_media_token: Callable[[ClientConnection], Awaitable[None]]
    disconnect: Callable[[ClientConnection], Awaitable[None]]
    close_with_auth_failure: Callable[[ClientConnection, str], Awaitable[None]]


def socket_open(client: ClientConnection) -> bool:
    """Reject completed hash work after the requesting transport has closed."""
    return getattr(client.websocket, "state", State.OPEN) == State.OPEN and not getattr(
        client.websocket, "closed", False
    )


def _prune(bucket: deque[float], now_s: float) -> None:
    """Drop expired auth-failure timestamps outside the active limit window."""
    threshold = now_s - AUTH_RATE_LIMIT_WINDOW_S
    while bucket and bucket[0] < threshold:
        bucket.popleft()


@dataclass
class SessionAdmission:
    """Own authentication requests, session replacement and world entry."""

    services: AdmissionServices
    failures_by_ip: dict[str, deque[float]] = field(default_factory=dict)
    failures_by_identity: dict[str, deque[float]] = field(default_factory=dict)
    retirement_tasks: set[asyncio.Task[None]] = field(default_factory=set)
    _hash_slots: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(AUTH_HASH_MAX_CONCURRENCY)
    )

    # Failure throttling

    def _identity_key(self, client: ClientConnection, packet: ClientPacket) -> str:
        """Build the username and address key used for auth failure throttling."""
        if isinstance(packet, (AuthLoginPacket, AuthRegisterPacket)):
            username = normalize_username(packet.username)
        elif isinstance(packet, AuthResumePacket):
            username = "resume"
        elif isinstance(packet, AuthReconnectPacket):
            username = "reconnect"
        else:
            username = "unknown"
        return f"{self.services.client_ip(client)}::{username}"

    def is_rate_limited(self, client: ClientConnection, packet: ClientPacket) -> bool:
        """Return True when recent auth failures exceed address or identity limits."""
        now_s = time.monotonic()
        ip_bucket = self.failures_by_ip.setdefault(
            self.services.client_ip(client), deque()
        )
        identity_bucket = self.failures_by_identity.setdefault(
            self._identity_key(client, packet), deque()
        )
        _prune(ip_bucket, now_s)
        _prune(identity_bucket, now_s)
        return (
            len(ip_bucket) >= AUTH_RATE_LIMIT_PER_IP
            or len(identity_bucket) >= AUTH_RATE_LIMIT_PER_IDENTITY
        )

    def record_failure(self, client: ClientConnection, packet: ClientPacket) -> None:
        """Record a failed auth attempt for address and identity throttling."""
        now_s = time.monotonic()
        self.failures_by_ip.setdefault(self.services.client_ip(client), deque()).append(
            now_s
        )
        self.failures_by_identity.setdefault(
            self._identity_key(client, packet), deque()
        ).append(now_s)

    def _clear_failures(self, client: ClientConnection, packet: ClientPacket) -> None:
        """Clear identity-scoped auth failures after a successful authentication."""
        bucket = self.failures_by_identity.get(self._identity_key(client, packet))
        if bucket:
            bucket.clear()

    async def failure_jitter(self) -> None:
        """Apply a small random delay to blunt high-resolution auth timing probes."""
        await asyncio.sleep(
            SYSTEM_RANDOM.uniform(
                AUTH_FAILURE_JITTER_MIN_MS, AUTH_FAILURE_JITTER_MAX_MS
            )
        )

    async def run_hash(self, func, /, *args, **kwargs):
        """Run a password hash in a worker thread behind bounded concurrency."""
        async with self._hash_slots:
            return await asyncio.to_thread(func, *args, **kwargs)

    # Authentication

    async def send_auth_required(self, client: ClientConnection) -> None:
        """Keep unauthenticated transports open for an intentional credential login."""
        grid_name, welcome_message, version, _ = self.services.branding()
        await self.services.delivery.send(
            client,
            AuthRequiredPacket(
                type="auth_required",
                message="Authentication required.",
                authPolicy=self.services.auth_policy(),
                gridName=grid_name,
                welcomeMessage=welcome_message,
                serverVersion=version.server or None,
                clientVersion=version.client or None,
                minClientVersion=version.min_client or None,
                # Cached 0.1.x pages use this key to request their first refresh.
                expectedClientRevision=version.client or None,
            ),
        )

    def _result(self, ok: bool, message: str, **fields: Any) -> AuthResultPacket:
        return AuthResultPacket(
            type="auth_result",
            ok=ok,
            message=message,
            authPolicy=self.services.auth_policy(),
            **fields,
        )

    async def handle_auth(
        self,
        client: ClientConnection,
        packet: ClientPacket,
        *,
        cookie_handshake: bool = False,
    ) -> bool:
        """Handle a credential or logout packet; return True when it was one."""
        services = self.services
        delivery = services.delivery
        credential = isinstance(packet, CREDENTIAL_PACKETS)
        if client.authenticated and credential:
            await delivery.send(client, self._result(False, "Already authenticated."))
            return True
        if credential and self.is_rate_limited(client, packet):
            LOGGER.warning(
                "auth rate limited id=%s ip=%s packet=%s",
                client.id,
                services.client_ip(client),
                packet.type,
            )
            await self.failure_jitter()
            await delivery.send(
                client,
                self._result(
                    False, "Too many authentication attempts. Try again shortly."
                ),
            )
            return True

        try:
            session: AuthSession | None = None
            proof: VerifiedLogin | None = None
            resume_token: str | None = None
            reconnect_token: str | None = None
            if isinstance(packet, AuthRegisterPacket):
                session = await self.run_hash(
                    services.auth.register,
                    packet.username,
                    packet.password,
                    email=packet.email,
                )
            elif isinstance(packet, AuthLoginPacket):
                proof = await self.run_hash(
                    services.auth.verify_login, packet.username, packet.password
                )
            elif isinstance(packet, AuthResumePacket):
                resume_token = packet.sessionToken
            elif isinstance(packet, AuthReconnectPacket):
                reconnect_token = packet.reconnectToken
            elif isinstance(packet, AuthLogoutPacket):
                await self._logout(client)
                return True
            else:
                return False
            # Once issuance starts, finish canonical cleanup even if this websocket
            # disappears. Cancelled Argon verification never reaches this operation.
            admission = asyncio.create_task(
                self._claim(client, session, proof, resume_token, reconnect_token)
            )
            interrupted = False
            while not admission.done():
                try:
                    await asyncio.shield(admission)
                except asyncio.CancelledError:
                    interrupted = True
            session = admission.result()
            if interrupted:
                raise asyncio.CancelledError
            LOGGER.info(
                "auth %s success id=%s ip=%s username=%s user_id=%s",
                packet.type.removeprefix("auth_"),
                client.id,
                services.client_ip(client),
                session.user.username,
                session.user.id,
            )
        except AuthError as exc:
            await self._refuse(client, packet, exc, cookie_handshake)
            return True
        except Exception:
            await self._refuse(client, packet, None, cookie_handshake)
            return True

        self._clear_failures(client, packet)
        if client.revoked:
            return True
        await delivery.send(
            client,
            self._result(
                True,
                "Authenticated.",
                sessionToken=session.token,
                reconnectToken=session.reconnect_token,
                username=session.user.username,
                role=session.user.role,
                voiceSendAllowed=services.has_permission(client, "voice.send"),
                adminMenuActions=services.admin_menu_actions(client),
                nickname=client.nickname,
            ),
        )
        async with services.gate.operation():
            if not client.revoked:
                await self.send_preflight(client)
        return True

    async def _logout(self, client: ClientConnection) -> None:
        services = self.services
        services.revoke_media(client)
        if client.session_token:
            services.auth.revoke_session_and_reconnect(client.session_token)
            client.session_token = None
        client.permissions = set()
        LOGGER.info(
            "auth logout id=%s ip=%s username=%s",
            client.id,
            services.client_ip(client),
            client.username,
        )
        await services.delivery.send(client, self._result(True, "Logged out."))
        await client.websocket.close()

    async def _refuse(
        self,
        client: ClientConnection,
        packet: ClientPacket,
        exc: AuthError | None,
        cookie_handshake: bool,
    ) -> None:
        """Answer a failed credential; ``exc`` is None for an unexpected error."""
        services = self.services
        if isinstance(packet, CREDENTIAL_PACKETS):
            self.record_failure(client, packet)
            await self.failure_jitter()
        if exc is None:
            LOGGER.exception(
                "auth unexpected error id=%s ip=%s packet=%s",
                client.id,
                services.client_ip(client),
                packet.type,
            )
            result = self._result(
                False, "Authentication failed due to a server error. Please try again."
            )
        else:
            message = str(exc)
            if isinstance(packet, AuthLoginPacket):
                message = AUTH_LOGIN_FAILURE_MESSAGE
            elif isinstance(packet, AuthResumePacket):
                message = (
                    AUTH_RESUME_FAILURE_MESSAGE
                    if exc.clear_resume_hint
                    else "We couldn't restore your session. Please try connecting again."
                )
            elif isinstance(packet, AuthReconnectPacket) and exc.clear_resume_hint:
                message = "That reconnect token is invalid or expired."
            LOGGER.warning(
                "auth failure id=%s ip=%s packet=%s reason=%s",
                client.id,
                services.client_ip(client),
                packet.type,
                str(exc),
            )
            result = self._result(
                False,
                message,
                clearResumeHint=(
                    isinstance(packet, (AuthResumePacket, AuthReconnectPacket))
                    and exc.clear_resume_hint
                ),
            )
        await services.delivery.send(client, result)
        if isinstance(packet, AuthResumePacket) and not cookie_handshake:
            await self.send_auth_required(client)

    async def _claim(
        self,
        client: ClientConnection,
        session: AuthSession | None,
        proof: VerifiedLogin | None,
        resume_token: str | None = None,
        reconnect_token: str | None = None,
    ) -> AuthSession:
        """Serialize session claims with world operations and fully retire old presence."""
        services = self.services
        auth = services.auth
        async with services.gate.operation(exclusive=True):
            if client.revoked or not socket_open(client):
                raise AuthError("Connection closed before authentication completed.")
            if proof is not None:
                session = auth.create_login_session(proof)
            elif reconnect_token:
                session = auth.claim_reconnect(reconnect_token)
            elif session is not None:
                session = replace(
                    auth.resume(session.token),
                    reconnect_token=session.reconnect_token,
                )
            elif resume_token:
                session = auth.resume(resume_token)
            else:
                raise AuthError("Missing authentication result.")
            replacing = proof is not None or bool(reconnect_token)
            previous = [
                old
                for old in services.authenticated().values()
                if old.user_id == session.user.id and old is not client
            ]
            if not replacing and any(
                not old.revoked and socket_open(old) for old in previous
            ):
                raise AuthError(
                    "This account is already signed in. Use password login to replace it.",
                    clear_resume_hint=True,
                )
            # No await between durable token replacement and refusing old requests.
            for old in previous:
                old.revoked = True
                old.permissions = set()
                if replacing:
                    old.session_replaced = True
            for old in previous:
                await services.disconnect(old)
                if replacing:
                    self._schedule_close(old)
            # Cleanup can restore an elevator landing and drop carried items. Load
            # the final canonical position only after that state has been persisted.
            if previous:
                user = auth.get_user_by_id(session.user.id)
                if user is None or user.status != "active":
                    raise AuthError("Account is disabled.")
                session = AuthSession(
                    session.session_id,
                    session.token,
                    user,
                    session.reconnect_token,
                )
            if client.revoked or not socket_open(client):
                if reconnect_token:
                    auth.revoke_session_and_reconnect(session.token)
                elif proof is not None:
                    auth.revoke(session.token)
                raise AuthError("Connection closed before authentication completed.")
            client.authenticated = True
            services.authenticated()[client.websocket] = client
            client.user_id = session.user.id
            client.username = session.user.username
            client.role = session.user.role
            client.permissions = set(session.user.permissions)
            client.session_token = session.token
            client.nickname = session.user.last_nickname or client.nickname
            self._prepare_nickname(client)
            client.saved_x = session.user.last_x
            client.saved_y = session.user.last_y
            client.saved_z = session.user.last_z
            client.saved_facing_deg = session.user.last_facing_deg
            return session

    # Replaced sessions

    async def _close_replaced(self, client: ClientConnection) -> None:
        """Notify an already-retired connection, then close without blocking its winner."""
        try:
            await self.services.delivery.send(client, SessionReplacedPacket())
        finally:
            await client.websocket.close()

    def _schedule_close(self, client: ClientConnection) -> None:
        """Track terminal shutdown separately from canonical world cleanup."""
        task = asyncio.create_task(self._close_replaced(client))
        self.retirement_tasks.add(task)

        def finished(done: asyncio.Task[None]) -> None:
            self.retirement_tasks.discard(done)
            if not done.cancelled() and done.exception() is not None:
                LOGGER.warning(
                    "replaced session close failed id=%s: %s",
                    client.id,
                    done.exception(),
                )

        task.add_done_callback(finished)

    # Preflight and world entry

    def _prepare_nickname(self, client: ClientConnection) -> None:
        """Reserve and persist canonical spelling before any identity packet is sent."""
        try:
            nickname = normalize_nickname(client.nickname)
        except ValueError:
            nickname = normalize_nickname(client.username or "User")
        base = nickname
        suffix = 1
        while self.services.nickname_taken(nickname, client.id):
            suffix += 1
            ending = f" ({suffix})"
            nickname = base[: NICKNAME_MAX_LENGTH - len(ending)] + ending
        if nickname != client.nickname and client.user_id:
            self.services.auth.set_last_nickname(client.user_id, nickname)
        client.nickname = nickname

    async def send_preflight(self, client: ClientConnection) -> None:
        """Prepare identity and send only version preflight before world admission."""
        services = self.services
        self._prepare_nickname(client)
        saved_x = getattr(client, "saved_x", None)
        saved_y = getattr(client, "saved_y", None)
        saved_z = getattr(client, "saved_z", None)
        saved_facing_deg = getattr(client, "saved_facing_deg", None)
        if (
            isinstance(saved_x, int)
            and isinstance(saved_y, int)
            and isinstance(saved_z, int)
            and services.platforms.contains(saved_x, saved_y, saved_z)
        ):
            client.x = saved_x
            client.y = saved_y
            client.z = saved_z
        else:
            client.x, client.y, client.z = services.platforms.spawn()
        client.facing_deg = (
            saved_facing_deg
            if isinstance(saved_facing_deg, int) and saved_facing_deg in FACING_DEGREES
            else 0
        )
        now_ms = services.now_ms()
        services.refresh_permissions(client)
        client.last_position_update_ms = now_ms
        client.next_movement_at_ms = 0
        client.last_movement_at_ms = None
        client.last_movement_interval_ms = 0
        client.world_ready = False
        _, _, version, instance_id = services.branding()
        await services.delivery.send(
            client,
            WelcomePacket(
                type="welcome",
                preflight=True,
                id=client.id,
                player=RemoteUser(
                    id=client.id,
                    userId=client.user_id,
                    nickname=client.nickname,
                    x=client.x,
                    y=client.y,
                    z=client.z,
                    facingDeg=client.facing_deg,
                    acousticZoneId=client_acoustic_zone_id(client),
                ),
                users=[],
                serverInfo={
                    "instanceId": instance_id,
                    **version.handshake(),
                    "expectedClientRevision": version.client,
                },
            ),
        )

    async def enter_world(self, client: ClientConnection) -> None:
        """Admit a client that finished preflight, then announce it to the world."""
        services = self.services
        rejection = None
        snapshot = None
        await services.expire_doors()
        async with services.gate.operation(exclusive=True):
            if client.revoked:
                return
            user = services.auth.get_user_by_id(client.user_id or "")
            if user is None:
                rejection = "Account deleted."
            elif user.status != "active":
                rejection = "Account is disabled."
            else:
                snapshot = self.activate(client)
        if rejection is not None:
            await services.close_with_auth_failure(client, rejection)
        elif snapshot is not None:
            try:
                welcome, inventory_ids = snapshot
                admitted = await services.delivery.admit(client, welcome)
            finally:
                if not client.world_ready:
                    services.clients().pop(client.websocket, None)
            if admitted:
                await self._publish(client, inventory_ids)

    def activate(
        self, client: ClientConnection
    ) -> tuple[WelcomePacket, tuple[str, ...]] | None:
        """Capture the welcome and the items it binds under the exclusive gate."""
        services = self.services
        if client.revoked:
            return None
        if (
            client.websocket in services.clients()
            or client.websocket in services.delivery.pending_admissions
        ):
            return None
        # Reserve this recipient's first write before enabling broadcasts.
        services.refresh_permissions(client)
        if not services.platforms.contains(client.x, client.y, client.z):
            client.x, client.y, client.z = services.platforms.spawn()
            services.persist_position(client, force=True)
        # The account's items return to its hands before anyone sees it arrive.
        inventory_ids = services.bind_inventory(client)
        snapshot = services.world_snapshot(client)
        client.admission_barrier = asyncio.Event()
        services.delivery.pending_admissions[client.websocket] = client
        return snapshot, inventory_ids

    async def _publish(
        self, client: ClientConnection, inventory_ids: tuple[str, ...]
    ) -> None:
        """Announce admitted presence and voice credentials outside the admission gate."""
        services = self.services
        delivery = services.delivery
        if client.revoked:
            return
        # Pending recipients receive map changes but do not participate in
        # occupant relocation until their first snapshot is delivered.
        if not services.platforms.contains(client.x, client.y, client.z):
            client.x, client.y, client.z = services.platforms.spawn()
            services.persist_position(client, force=True)
            await delivery.send(client, client_position_packet(client))
        await services.connected(client)
        services.persist_last_seen(client, force=True)
        LOGGER.info(
            "client authenticated id=%s user_id=%s username=%s total=%d",
            client.id,
            client.user_id,
            client.username,
            len(services.clients()),
        )
        await delivery.broadcast(client_position_packet(client), exclude=client)
        await services.publish_inventory(client, inventory_ids)
        await services.send_media_token(client)
        await delivery.broadcast(
            BroadcastNicknamePacket(
                type="update_nickname", id=client.id, nickname=client.nickname
            ),
            exclude=client,
        )
        await delivery.broadcast(
            BroadcastChatMessagePacket(
                type="chat_message",
                message=f"{client.nickname} has logged in.",
                system=True,
            ),
            exclude=client,
        )
