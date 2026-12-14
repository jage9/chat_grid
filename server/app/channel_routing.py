"""Route audio channel inputs to the outputs each listener hears, and mix them.

Inputs are switched-on microphones (the talkers they pick up), switched-on
items sending their emitted sound to a channel, and rule sounds played on a
channel. Outputs are switched-on items receiving the channel, each heard
within its own range, and the channel's region output: everyone in a named
region, or everyone in the named region each input is in (with the channel's
choice for inputs outside every named region).

A microphone picks up everyone with voice permission within its sensitivity
distance, full at the microphone and fading smoothly to faint at that
distance; a solid wall between them blocks it.

Mixing: an input set to duck or interrupt lowers or silences every
lower-priority input on its channel while it is active. A transmitter or rule
sound is active while it plays; a microphone is active whenever it is on, or
only while someone it picks up is speaking, as its
activation says. Playheads keep running on the grid, so ducked or interrupted
media resumes where it would have been. Gains are worked out from the set of
active inputs, so overlapping announcements restore only after the last ends.

Nothing is mixed on the grid. Each listener gets a ``channel_routes`` packet
naming the outputs they hear and the inputs playing on those channels, with
gains; the browser plays every input from every output. A talker's own voice
is included, and the browser plays it from its own microphone. Talkers' allowed
LiveKit listeners widen to everyone their voice reaches through a channel.
Routes are worked out once per committed world event and shared by every
listener's projection; timers for speaking and rule sounds push changes.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from itertools import count
from typing import TYPE_CHECKING

from .acoustic_zones import acoustic_point
from .acoustics import AcousticEvaluator, AcousticPoint
from .client import ClientConnection
from .item_playback import emit_reference
from .items.microphone_capability import is_microphone
from .protocol_models.audio import (
    ChannelInput,
    ChannelOutput,
    ChannelRoutesPacket,
    ChannelSoundPacket,
)
from .protocol_models.items import ItemRemovePacket, ItemUpsertPacket, WorldItem
from .protocol_models.session import WorldRestoredPacket
from .protocol_models.spaces import AudioChannel, NamedRegion
from .world_audio_sources import item_source_id

if TYPE_CHECKING:
    from .server import SignalingServer

#: How loud ducked audio plays while something higher-priority is active.
DUCK_GAIN = 0.25
#: Maximum age of a client speaking observation without a refresh.
SPEAKING_EXPIRY_SECONDS = 6.0
#: How long a rule sound holds the channel when its length is unknown.
DEFAULT_SOUND_SECONDS = 5.0
#: How loud someone right at the sensitivity distance is picked up.
EDGE_GAIN = 0.1
_SOUND_IDS = count(1)


def pickup_gain(distance: float, sensitivity: float) -> float:
    """Full at the microphone, easing to ``EDGE_GAIN`` at the sensitivity distance.

    With a sensitivity of 3, someone 0, 1, 2 and 3 squares away is picked up at
    about 100, 77, 33 and 10 percent; further away, not at all.
    """
    if sensitivity <= 0 or distance > sensitivity:
        return 0.0
    t = distance / sensitivity
    return 1 - (1 - EDGE_GAIN) * t * t * (3 - 2 * t)


@dataclass(frozen=True)
class MixerInput:
    """One input as the mixer sees it."""

    id: str
    channel: str
    priority: int
    behavior: str
    active: bool
    point: AcousticPoint | None


def mix(inputs: Iterable[MixerInput]) -> dict[str, float]:
    """Each input's gain once higher-priority active inputs duck or interrupt it."""
    entries = list(inputs)
    interrupts: dict[str, int] = {}
    ducks: dict[str, int] = {}
    for entry in entries:
        if not entry.active or entry.behavior == "mix":
            continue
        priorities = interrupts if entry.behavior == "interrupt" else ducks
        priorities[entry.channel] = max(
            priorities.get(entry.channel, 0), entry.priority
        )

    gains: dict[str, float] = {}
    for entry in entries:
        if interrupts.get(entry.channel, 0) > entry.priority:
            gains[entry.id] = 0.0
        elif ducks.get(entry.channel, 0) > entry.priority:
            gains[entry.id] = DUCK_GAIN
        else:
            gains[entry.id] = 1.0
    return gains


@dataclass
class _Sound:
    channel: str
    item_id: str
    priority: int
    behavior: str
    point: AcousticPoint | None


@dataclass
class _State:
    inputs: list[MixerInput] = field(default_factory=list)
    gains: dict[str, float] = field(default_factory=dict)
    # channel -> (mic input id, talker id, pickup gain)
    voices: dict[str, list[tuple[str, str, float]]] = field(default_factory=dict)
    # channel -> (item input id, item id)
    media: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    # listener id -> outputs
    outputs: dict[str, list[ChannelOutput]] = field(default_factory=dict)
    # talker id -> microphones picking them up, as (id, title)
    picked_up: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    # talker id -> listeners their voice reaches
    voice_listeners: dict[str, set[str]] = field(default_factory=dict)


class ChannelRouting:
    """Work out channel routes lazily, mix inputs and push changes to listeners."""

    def __init__(self, server: SignalingServer) -> None:
        """Bind the world whose channels, items and regions are routed."""
        self.server = server
        self._state: _State | None = None
        self._announced: dict[str, list[tuple[str, str]]] = {}
        self._projected: dict[str, tuple[object, ...]] = {}
        self._revision = 0
        self._last_voice_listeners: dict[str, set[str]] = {}
        # Items kept indexed from item changes, so routing never scans the world.
        self._index_ready = False
        self._microphones: set[str] = set()
        self._receivers: dict[str, set[str]] = {}
        self._senders: dict[str, set[str]] = {}
        self._speaking: set[str] = set()
        self._sounds: dict[str, _Sound] = {}
        self._timers: dict[str, asyncio.Task[None]] = {}

    def _after(
        self, key: str, seconds: float, work: Callable[[], Awaitable[None]]
    ) -> None:
        """Run work once after a delay, replacing any pending work under the key."""
        self._cancel(key)
        tasks = self.server._world_tasks

        async def run() -> None:
            await tasks.sleep(seconds)
            self._timers.pop(key, None)
            await work()

        self._timers[key] = tasks.spawn(("channels", key), run())

    def _cancel(self, key: str) -> None:
        task = self._timers.pop(key, None)
        if task is not None:
            task.cancel()

    # Index

    def _ensure_index(self) -> None:
        if self._index_ready:
            return
        self._index_ready = True
        self._microphones, self._receivers, self._senders = set(), {}, {}
        for item_id in list(self.server.items):
            self._index(item_id)

    def _index(self, item_id: str) -> None:
        self._microphones.discard(item_id)
        for index in (self._receivers, self._senders):
            for members in index.values():
                members.discard(item_id)
        item = self.server.items.get(item_id)
        if item is None:
            return
        if is_microphone(item):
            self._microphones.add(item_id)
        receive = item.params.get("channelReceive")
        if isinstance(receive, str) and receive:
            self._receivers.setdefault(receive, set()).add(item_id)
        send = item.params.get("channelSend")
        if isinstance(send, str) and send and emit_reference(item):
            self._senders.setdefault(send, set()).add(item_id)

    def commit(self, event: object) -> None:
        """Forget routes after a committed world change and keep the index current."""
        self._state = None
        if not self._index_ready:
            return
        if isinstance(event, ItemUpsertPacket):
            self._index(event.item.id)
        elif isinstance(event, ItemRemovePacket):
            self._index(event.itemId)
        elif isinstance(event, WorldRestoredPacket):
            self._index_ready = False

    def invalidate(self) -> None:
        """Forget the routes; the next reader recomputes them."""
        self._state = None

    def _current(self) -> _State:
        if self._state is None:
            self._state = self._compute()
            if self._state.voice_listeners != self._last_voice_listeners:
                self._last_voice_listeners = self._state.voice_listeners
                self._revision += 1
        return self._state

    @property
    def revision(self) -> int:
        """Counts changes in who hears whom, so voice projections resend."""
        self._current()
        return self._revision

    # Queries

    def listeners_of(self, talker: ClientConnection) -> list[str]:
        """Everyone a talker reaches through a channel, for LiveKit forwarding."""
        return sorted(self._current().voice_listeners.get(talker.id, ()))

    def routes_for(self, listener: ClientConnection) -> ChannelRoutesPacket:
        """What one listener hears through channels, in a stable order."""
        state = self._current()
        outputs = state.outputs.get(listener.id, [])
        heard: dict[str, set[str | None]] = {}
        for output in outputs:
            heard.setdefault(output.channelId, set()).add(output.inputId)
        inputs: list[ChannelInput] = []
        for channel, scopes in sorted(heard.items()):

            def reaches(group: str) -> bool:
                return None in scopes or group in scopes

            for group, talker, gain in state.voices.get(channel, []):
                if reaches(group):
                    inputs.append(
                        ChannelInput(
                            channelId=channel,
                            id=group,
                            kind="voice",
                            talkerId=talker,
                            gain=round(gain * state.gains.get(group, 1.0), 3),
                        )
                    )
            for group, item_id in state.media.get(channel, []):
                if reaches(group):
                    inputs.append(
                        ChannelInput(
                            channelId=channel,
                            id=group,
                            kind="media",
                            itemId=item_id,
                            gain=round(state.gains.get(group, 1.0), 3),
                        )
                    )
        return ChannelRoutesPacket(outputs=outputs, inputs=inputs)

    def project(self, listener: ClientConnection, event: object) -> object | None:
        """Send a listener's routes when they changed, under the triggering write."""
        if not self._active(listener):
            return None
        packet = self.routes_for(listener)
        signature = (
            tuple(
                (o.channelId, o.sourceId, o.inputId, o.gain, o.localGain)
                for o in packet.outputs
            ),
            tuple(
                (i.channelId, i.id, i.talkerId, i.itemId, i.gain) for i in packet.inputs
            ),
        )
        previous = self._projected.get(listener.id)
        if previous == signature and not isinstance(event, WorldRestoredPacket):
            return None
        if previous is None and not packet.outputs and not packet.inputs:
            self._projected[listener.id] = signature
            return None
        self._projected[listener.id] = signature
        return packet

    async def publish(self) -> None:
        """Push changed routes to every listener after a change no event carries."""
        self.invalidate()
        for client in list(self.server.clients.values()):
            packet = self.project(client, None)
            if packet is not None:
                await self.server.delivery.send(client, packet)
        # Voice forwarding follows who hears whom.
        await self._refresh_voice()
        await self.announce()

    async def _refresh_voice(self) -> None:
        voice = self.server.voice_acoustics
        for client in list(self.server.clients.values()):
            packet = voice.project(client, None)
            if packet is not None:
                await self.server.delivery.send(client, packet)

    def forget(self, client_id: str) -> None:
        """Drop a session's routes, speaking state and announcement memory."""
        self._announced.pop(client_id, None)
        self._projected.pop(client_id, None)
        self._speaking.discard(client_id)
        self._cancel(f"speaking:{client_id}")

    # Speaking and rule sounds

    async def set_speaking(self, client: ClientConnection, speaking: bool) -> None:
        """Accept short-lived observations only from eligible voice senders."""
        self._cancel(f"speaking:{client.id}")
        was_speaking = client.id in self._speaking
        speaking = (
            speaking
            and self._active(client)
            and self.server._client_has_permission(client, "voice.send")
        )
        if speaking:
            self._speaking.add(client.id)

            async def expire() -> None:
                self._speaking.discard(client.id)
                await self.publish()

            self._after(f"speaking:{client.id}", SPEAKING_EXPIRY_SECONDS, expire)
        else:
            self._speaking.discard(client.id)
        if was_speaking != speaking:
            await self.publish()

    async def play_sound(
        self,
        item: WorldItem,
        channel_id: str,
        url: str,
        gain: float | None,
        seconds: float | None,
        priority: int,
        behavior: str,
    ) -> bool:
        """Play a rule's one-shot from a channel's outputs; False if it has none."""
        channel = self.server.channel_service.find(channel_id)
        if channel is None:
            return False
        sound_id = f"sound:{next(_SOUND_IDS)}"
        sound = _Sound(channel.id, item.id, priority, behavior, self._item_point(item))
        self._sounds[sound_id] = sound
        self.invalidate()
        state = self._current()
        listeners = [
            client
            for client in self.server.clients.values()
            if any(
                output.channelId == channel.id and output.inputId in (None, sound_id)
                for output in state.outputs.get(client.id, [])
            )
        ]
        # Region outputs scoped to this sound need the routes before the sound.
        await self.publish()
        packet = ChannelSoundPacket(
            channelId=channel.id, inputId=sound_id, sound=url, gain=gain
        )
        for client in listeners:
            await self.server.delivery.send(client, packet)

        async def end() -> None:
            if self._sounds.pop(sound_id, None) is not None:
                await self.publish()

        self._after(sound_id, seconds or DEFAULT_SOUND_SECONDS, end)
        return bool(listeners)

    # Rules

    async def announce(self) -> None:
        """Fire each microphone's rules as it starts or stops picking someone up."""
        if not self._announced and not self._microphones_present():
            return
        picked_up = self._current().picked_up
        rules = self.server.item_runtime.rules
        for talker_id in sorted(set(picked_up) | set(self._announced)):
            now = [mic for mic, _ in picked_up.get(talker_id, [])]
            before = [mic for mic, _ in self._announced.get(talker_id, [])]
            if now == before:
                continue
            if now:
                self._announced[talker_id] = picked_up[talker_id]
            else:
                self._announced.pop(talker_id, None)
            client = self.server.item_runtime.get_client_by_id(talker_id)
            if client is None:
                continue
            for trigger, changed in (
                ("mic_released", [mic for mic in before if mic not in now]),
                ("mic_picked_up", [mic for mic in now if mic not in before]),
            ):
                for mic_id in changed:
                    microphone = self.server.items.get(mic_id)
                    if microphone is not None:
                        rules.fire(
                            trigger, microphone, client, self.destination(microphone)
                        )

    def _microphones_present(self) -> bool:
        self._ensure_index()
        return bool(self._microphones)

    def destination(self, microphone: WorldItem) -> str:
        """Where a microphone plays, as its rules' {result}: its channel's name."""
        channel = self.server.channel_service.find(microphone.params.get("micChannel"))
        return channel.name if channel is not None else "no channel"

    # Computation

    def _active(self, client: ClientConnection) -> bool:
        return (
            client.authenticated
            and client.world_ready
            and not client.revoked
            and not client.session_replaced
        )

    def _item_point(self, item: WorldItem) -> AcousticPoint | None:
        """Where an item hears and is heard from: its holder, or its own square."""
        if item.parentItemId is not None:
            return None
        if item.carrierId is not None:
            holder = self.server.item_runtime.get_client_by_id(item.carrierId)
            if holder is None:
                return None
            return acoustic_point(holder, self.server.incline_service)
        return AcousticPoint(item.x, item.y, item.z, f"floor:{item.z}")

    def _members(self, index: dict[str, set[str]], channel: str) -> list[WorldItem]:
        return [
            item
            for item_id in sorted(index.get(channel, ()))
            if (item := self.server.items.get(item_id)) is not None
            and item.params.get("enabled", True) is not False
            and item.parentItemId is None
        ]

    def receivers(self, channel: str) -> list[WorldItem]:
        """Switched-on items playing a channel."""
        self._ensure_index()
        return self._members(self._receivers, channel)

    def senders(self, channel: str) -> list[WorldItem]:
        """Switched-on items sending their emitted sound to a channel."""
        self._ensure_index()
        return self._members(self._senders, channel)

    def microphones(self) -> list[WorldItem]:
        """Every item set up as a microphone, on or off."""
        self._ensure_index()
        return [
            item
            for item_id in sorted(self._microphones)
            if (item := self.server.items.get(item_id)) is not None
        ]

    def _named_region(self, channel: AudioChannel) -> NamedRegion | None:
        return self.server.region_service.regions.get(channel.region)

    def region_at(self, point: AcousticPoint | None) -> NamedRegion | None:
        """The smallest named region containing a point."""
        if point is None:
            return None
        found = self.server.region_service.at_position(point.x, point.y, point.z)
        return found[0] if found else None

    def plays_somewhere(self, channel: AudioChannel) -> bool:
        """Whether anything plays the channel: a receiving item or a region output."""
        if self.receivers(channel.id):
            return True
        if channel.regionOutput == "named region":
            return self._named_region(channel) is not None
        return channel.regionOutput == "input region"

    def _compute(self) -> _State:
        self._ensure_index()
        state = _State()
        server = self.server
        channels = server.channel_service.channels
        if not channels:
            return state
        clients = [client for client in server.clients.values() if self._active(client)]
        evaluator: AcousticEvaluator | None = None

        def plan(a: AcousticPoint, b: AcousticPoint):
            nonlocal evaluator
            if evaluator is None:
                evaluator = AcousticEvaluator(
                    server.structure_service,
                    server.world_acoustics.sample_enclosures()[1],
                )
            return evaluator.plan(a, b)

        talkers = [
            client
            for client in clients
            if server._client_has_permission(client, "voice.send")
        ]
        for microphone in self.microphones():
            channel = channels.get(str(microphone.params.get("micChannel", "")))
            if (
                channel is None
                or microphone.params.get("enabled") is not True
                or not self.plays_somewhere(channel)
            ):
                continue
            point = self._item_point(microphone)
            if point is None:
                continue
            sensitivity = float(microphone.params.get("micSensitivity", 3))
            volume = float(microphone.params.get("micVolume", 100)) / 100
            group = f"mic:{microphone.id}"
            picked: list[tuple[ClientConnection, float]] = []
            for talker in talkers:
                where = acoustic_point(talker, server.incline_service)
                distance = math.dist(
                    (point.x, point.y, point.z), (where.x, where.y, where.z)
                )
                gain = pickup_gain(distance, sensitivity)
                if gain > 0 and distance > 0:
                    walls = plan(point, where)
                    gain = gain * walls.walls.gain if walls.can_transmit else 0.0
                if gain > 0:
                    picked.append((talker, gain * volume))
            behavior = str(microphone.params.get("micBehavior", "mix"))
            speaking = any(talker.id in self._speaking for talker, _ in picked)
            always = microphone.params.get("micActivation") == "while enabled"
            state.inputs.append(
                MixerInput(
                    group,
                    channel.id,
                    int(microphone.params.get("micPriority", 5)),
                    behavior,
                    behavior != "mix" and (always or speaking),
                    point,
                )
            )
            for talker, gain in picked:
                state.picked_up.setdefault(talker.id, []).append(
                    (microphone.id, microphone.title)
                )
                state.voices.setdefault(channel.id, []).append((group, talker.id, gain))
        for channel in channels.values():
            for sender in self.senders(channel.id):
                group = f"item:{sender.id}"
                state.media.setdefault(channel.id, []).append((group, sender.id))
                state.inputs.append(
                    MixerInput(
                        group,
                        channel.id,
                        int(sender.params.get("channelPriority", 1)),
                        str(sender.params.get("channelBehavior", "mix")),
                        True,
                        self._item_point(sender),
                    )
                )
        for sound_id, sound in self._sounds.items():
            if sound.channel in channels:
                state.inputs.append(
                    MixerInput(
                        sound_id,
                        sound.channel,
                        sound.priority,
                        sound.behavior,
                        True,
                        sound.point,
                    )
                )
        # Local receiver audio participates in priority comparisons only.
        # It must never become an input for other receivers or regions.
        local = [
            MixerInput(
                f"local:{item.id}",
                channel.id,
                int(item.params.get("channelPriority", 1)),
                "mix",
                False,
                None,
            )
            for channel in channels.values()
            for item in self.receivers(channel.id)
            if emit_reference(item)
        ]
        state.gains = mix([*state.inputs, *local])
        self._compute_outputs(state, channels, clients)
        return state

    def _compute_outputs(
        self,
        state: _State,
        channels: dict[str, AudioChannel],
        clients: list[ClientConnection],
    ) -> None:
        server = self.server

        def add(listener: ClientConnection, output: ChannelOutput) -> None:
            outputs = state.outputs.setdefault(listener.id, [])
            if output not in outputs:
                outputs.append(output)

        def inside(region: NamedRegion) -> list[ClientConnection]:
            bounds = region.bounds()
            return [
                client
                for client in clients
                if bounds.contains(*server.incline_service.spatial_position(client))
            ]

        for channel in sorted(channels.values(), key=lambda c: c.id):
            gain = round(channel.volume / 100, 3)
            for receiver in self.receivers(channel.id):
                source = item_source_id(receiver.id)
                for listener in server.world_acoustics.item_listeners(receiver):
                    if self._active(listener):
                        add(
                            listener,
                            ChannelOutput(
                                channelId=channel.id,
                                sourceId=source,
                                gain=gain,
                                localGain=state.gains.get(f"local:{receiver.id}", 1.0),
                            ),
                        )
            if channel.regionOutput == "named region":
                region = self._named_region(channel)
                for listener in inside(region) if region is not None else []:
                    add(listener, ChannelOutput(channelId=channel.id, gain=gain))
            elif channel.regionOutput == "input region":
                for entry in state.inputs:
                    if entry.channel != channel.id or entry.point is None:
                        continue
                    region = self.region_at(entry.point)
                    if region is not None:
                        hearers = inside(region)
                    elif channel.outside == "nowhere":
                        hearers = []
                    else:
                        z = entry.point.z
                        hearers = [
                            client
                            for client in clients
                            if channel.outside == "everywhere" or client.z == z
                        ]
                    for listener in hearers:
                        add(
                            listener,
                            ChannelOutput(
                                channelId=channel.id, inputId=entry.id, gain=gain
                            ),
                        )
        # Who hears each talker, for LiveKit forwarding.
        for listener_id, outputs in state.outputs.items():
            scopes: dict[str, set[str | None]] = {}
            for output in outputs:
                scopes.setdefault(output.channelId, set()).add(output.inputId)
            for channel_id, groups in scopes.items():
                for group, talker, _ in state.voices.get(channel_id, []):
                    if None in groups or group in groups:
                        state.voice_listeners.setdefault(talker, set()).add(listener_id)

    # World issues

    def issues(self) -> list[str]:
        """Microphones, transmitters, receivers and rules that would play nowhere."""
        found: list[str] = []
        channels = self.server.channel_service
        for microphone in self.microphones():
            name = f"{microphone.title}, microphone"
            reference = microphone.params.get("micChannel")
            channel = channels.find(reference)
            if not reference:
                found.append(f"{name}: choose a channel.")
            elif channel is None:
                found.append(f"{name}: its channel no longer exists.")
            elif not self.plays_somewhere(channel):
                found.append(f"{name}: {self._nowhere(channel)}")
        self._ensure_index()
        for index, label in (
            (self._senders, "sends to"),
            (self._receivers, "receives"),
        ):
            for reference in sorted(index):
                if channels.find(reference) is not None:
                    continue
                for item_id in sorted(index[reference]):
                    item = self.server.items.get(item_id)
                    if item is not None:
                        found.append(
                            f"{item.title}: it {label} a channel that no longer exists."
                        )
        for channel in sorted(
            channels.channels.values(), key=lambda c: c.name.casefold()
        ):
            if self.senders(channel.id) and not self.plays_somewhere(channel):
                found.append(f"{channel.name}: {self._nowhere(channel)}")
            if (
                channel.regionOutput == "named region"
                and self._named_region(channel) is None
            ):
                found.append(f"{channel.name}: choose the region it plays in.")
        return found

    def _nowhere(self, channel: AudioChannel) -> str:
        return (
            f"nothing plays {channel.name}. Set an item's Receive channel to it, "
            "or give the channel a region output."
        )
