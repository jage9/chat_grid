"""Route people picked up by PA microphones to channel speakers and regions.

A switched-on PA microphone picks up everyone with voice permission within
its sensitivity distance, full at the microphone and fading smoothly to faint
at that distance; a solid wall between them blocks it. It then plays them
either on a PA channel, from every item whose emitted sound is that channel,
or evenly to everyone in a named region. A microphone set to this region
outside every named region plays to its floor, the whole grid or nowhere, as
its **Outside named regions** says.

Going on and off a microphone fires its "picks someone up" and "stops picking
someone up" rules, whose default says so; {result} names where it plays.

Any emitter can be a transmitter too: with **Send to PA channel** set, its
emitted sound plays from that channel's speakers instead of where it stands,
while it is on. Microphones keep playing through the same speakers on top.

Nothing is mixed on the grid. Each listener gets ``paRoutes`` in its voice
packet naming the talker, where to place them (a speaker's emitted-sound
source, or none for a region) and the pickup gain. A talker's own routes are
included, and the browser plays them from its own microphone. Each talker's
allowed listeners widen to everyone else a route reaches, so LiveKit forwards
the voice.
A speaker's item packet carries the transmitter's playback, so the browser
plays the stream as that item's emitted sound; turning the transmitter off
returns the speakers to plain PA playback.
The routes are worked out once per committed world event and shared by every
listener's projection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .acoustic_zones import acoustic_point
from .acoustics import AcousticEvaluator, AcousticPoint
from .client import ClientConnection
from .item_playback import emit_reference
from .protocol_models.audio import ItemSoundPlayback, VoicePaRoute
from .protocol_models.items import WorldItem
from .world_audio_sources import item_source_id

if TYPE_CHECKING:
    from .server import SignalingServer

MICROPHONE = "pa_microphone"
# A this-region microphone's {result} while it is outside every named region.
OUTSIDE_NAMES = {"this floor": "this floor", "everywhere": "the whole grid"}
# How loud someone right at the sensitivity distance is picked up.
EDGE_GAIN = 0.1


def pickup_gain(distance: float, sensitivity: float) -> float:
    """Full at the microphone, easing to ``EDGE_GAIN`` at the sensitivity distance.

    With a sensitivity of 3, someone 0, 1, 2 and 3 squares away is picked up at
    about 100, 77, 33 and 10 percent; further away, not at all.
    """
    if sensitivity <= 0 or distance > sensitivity:
        return 0.0
    t = distance / sensitivity
    return 1 - (1 - EDGE_GAIN) * t * t * (3 - 2 * t)


@dataclass
class _State:
    # listener id -> (talker id, speaker source id or None) -> gain
    routes: dict[str, dict[tuple[str, str | None], float]] = field(default_factory=dict)
    # talker id -> the microphones picking them up, as (id, title)
    picked_up: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    def listeners_of(self, talker_id: str) -> list[str]:
        return sorted(
            listener
            for listener, routes in self.routes.items()
            if any(talker == talker_id for talker, _ in routes)
        )


class PaSystem:
    """Work out PA routes lazily and tell people when they go on or off the PA."""

    def __init__(self, server: SignalingServer) -> None:
        """Bind the world whose microphones, speakers and regions are routed."""
        self.server = server
        self._state: _State | None = None
        self._announced: dict[str, list[tuple[str, str]]] = {}
        # Bumped whenever the routes differ from the last computed set.
        self._revision = 0
        self._last_routes: dict[str, dict[tuple[str, str | None], float]] = {}
        # Microphones, and speakers by channel reference, kept up to date from
        # item changes so routing never scans the whole world.
        self._microphones: set[str] | None = None
        self._speakers: dict[str, set[str]] = {}
        # Emitters sending to a channel, by channel reference.
        self._transmitters: dict[str, set[str]] = {}
        # What each channel's speakers were last published playing.
        self._feeds: dict[str, tuple[object, ...]] = {}

    def _indexed(self) -> set[str]:
        if self._microphones is None:
            self._microphones = set()
            self._speakers = {}
            self._transmitters = {}
            for item_id in list(self.server.items):
                self._index(item_id)
        return self._microphones

    def _index(self, item_id: str) -> None:
        assert self._microphones is not None
        self._microphones.discard(item_id)
        for index in (self._speakers, self._transmitters):
            for members in index.values():
                members.discard(item_id)
        item = self.server.items.get(item_id)
        if item is None:
            return
        if item.type == MICROPHONE:
            self._microphones.add(item_id)
            return
        reference = emit_reference(item)
        send = str(item.params.get("paChannel") or "")
        if reference and send.startswith("sound:"):
            self._transmitters.setdefault(send, set()).add(item_id)
        if reference.startswith("sound:"):
            sound = self.server.sound_library.find(reference.removeprefix("sound:"))
            if sound is not None and sound.kind == "pa":
                self._speakers.setdefault(reference, set()).add(item_id)

    def item_changed(self, item_id: str) -> None:
        """Reindex one item after it was added, edited or removed."""
        if self._microphones is not None:
            self._index(item_id)

    def reset_index(self) -> None:
        """Rebuild the index on next use, as after a world restore."""
        self._microphones = None

    def invalidate(self) -> None:
        """Forget the routes after a world change; the next reader recomputes them."""
        self._state = None

    def _current(self) -> _State:
        if self._state is None:
            self._state = self._compute()
            if self._state.routes != self._last_routes:
                self._last_routes = self._state.routes
                self._revision += 1
        return self._state

    @property
    def revision(self) -> int:
        """Counts route changes, so projections know to resend without movement."""
        self._current()
        return self._revision

    def routes_for(self, listener: ClientConnection) -> list[VoicePaRoute]:
        """The PA routes one listener hears, in a stable order."""
        routes = self._current().routes.get(listener.id, {})
        return [
            VoicePaRoute(talkerId=talker, sourceId=source, gain=round(gain, 3))
            for (talker, source), gain in sorted(
                routes.items(), key=lambda entry: (entry[0][0], entry[0][1] or "")
            )
        ]

    def listeners_of(self, talker: ClientConnection) -> list[str]:
        """Everyone a talker reaches through the PA, for LiveKit forwarding."""
        return self._current().listeners_of(talker.id)

    async def announce(self) -> None:
        """Fire each microphone's rules as it starts or stops picking someone up."""
        if not self._announced and not self._indexed():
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
                ("pa_released", [mic for mic in before if mic not in now]),
                ("pa_picked_up", [mic for mic in now if mic not in before]),
            ):
                for mic_id in changed:
                    microphone = self.server.items.get(mic_id)
                    if microphone is not None:
                        rules.fire(
                            trigger, microphone, client, self.destination(microphone)
                        )

    def destination(self, microphone: WorldItem) -> str:
        """Where a microphone plays, as its rules' {result}: a channel or region name."""
        mode = microphone.params.get("paMode", "channel")
        if mode == "channel":
            channel = str(microphone.params.get("paChannel", ""))
            sound = self.server.sound_library.find(channel.removeprefix("sound:"))
            return sound.name if sound is not None else "no channel"
        region = self.region_for(microphone)
        if region is not None:
            return region.name
        if mode == "this region":
            return OUTSIDE_NAMES.get(str(microphone.params.get("paOutside")), "nowhere")
        return "no region"

    def forget(self, client_id: str) -> None:
        """Drop announcement memory for a session that left."""
        self._announced.pop(client_id, None)

    # Computation

    def _active(self, client: ClientConnection) -> bool:
        return (
            client.authenticated
            and client.world_ready
            and not client.revoked
            and not client.session_replaced
        )

    def _microphone_point(self, item: WorldItem) -> AcousticPoint | None:
        """Where a microphone listens from: its holder, or its own square."""
        if item.parentItemId is not None:
            return None
        if item.carrierId is not None:
            holder = self.server.item_runtime.get_client_by_id(item.carrierId)
            if holder is None:
                return None
            return acoustic_point(holder, self.server.incline_service)
        return AcousticPoint(item.x, item.y, item.z, f"floor:{item.z}")

    def _compute(self) -> _State:
        state = _State()
        server = self.server
        microphones = [
            item
            for item_id in sorted(self._indexed())
            if (item := server.items.get(item_id)) is not None
            and item.params.get("enabled") is True
        ]
        if not microphones:
            return state
        clients = [client for client in server.clients.values() if self._active(client)]
        talkers = [
            client
            for client in clients
            if server._client_has_permission(client, "voice.send")
        ]
        evaluator: AcousticEvaluator | None = None
        for microphone in microphones:
            point = self._microphone_point(microphone)
            if point is None:
                continue
            sensitivity = float(microphone.params.get("paSensitivity", 3))
            volume = float(microphone.params.get("paVolume", 100)) / 100
            picked: list[tuple[ClientConnection, float]] = []
            for talker in talkers:
                where = acoustic_point(talker, server.incline_service)
                distance = math.dist(
                    (point.x, point.y, point.z), (where.x, where.y, where.z)
                )
                gain = pickup_gain(distance, sensitivity)
                if gain <= 0:
                    continue
                if distance > 0:
                    if evaluator is None:
                        evaluator = AcousticEvaluator(
                            server.structure_service,
                            server.world_acoustics.sample_enclosures()[1],
                        )
                    plan = evaluator.plan(point, where)
                    if not plan.can_transmit:
                        continue
                    gain *= plan.walls.gain
                if gain > 0:
                    picked.append((talker, gain * volume))
            destinations = (
                self._destinations(microphone, point, clients) if picked else []
            )
            if not destinations:
                # Playing nowhere, it puts nobody on the PA.
                continue
            for talker, _ in picked:
                state.picked_up.setdefault(talker.id, []).append(
                    (microphone.id, microphone.title)
                )
            for listener, source, level in destinations:
                routes = state.routes.setdefault(listener.id, {})
                # Talkers hear themselves too, as people do over a real PA.
                for talker, gain in picked:
                    if gain * level <= 0:
                        continue
                    key = (talker.id, source)
                    routes[key] = max(routes.get(key, 0.0), gain * level)
        state.routes = {key: value for key, value in state.routes.items() if value}
        return state

    def _destinations(
        self,
        microphone: WorldItem,
        point: AcousticPoint,
        clients: list[ClientConnection],
    ) -> list[tuple[ClientConnection, str | None, float]]:
        """Each listener the microphone plays to, the speaker they hear it from and its volume."""
        mode = microphone.params.get("paMode", "channel")
        if mode == "channel":
            channel = str(microphone.params.get("paChannel", ""))
            if not channel.startswith("sound:"):
                return []
            found: list[tuple[ClientConnection, str | None, float]] = []
            # The channel's library volume applies to everything its speakers play.
            volume = self.server.sound_library.gain(channel)
            volume = 1.0 if volume is None else volume
            for speaker in self.speakers(channel):
                source = item_source_id(speaker.id)
                found.extend(
                    (listener, source, volume)
                    for listener in self.server.world_acoustics.item_listeners(speaker)
                )
            return found
        region = self.region_for(microphone, point)
        if region is None:
            outside = microphone.params.get("paOutside", "this floor")
            if mode != "this region" or outside == "nowhere":
                return []
            return [
                (client, None, 1.0)
                for client in clients
                if outside == "everywhere" or client.z == point.z
            ]
        bounds = region.bounds()
        return [
            (client, None, 1.0)
            for client in clients
            if bounds.contains(*self.server.incline_service.spatial_position(client))
        ]

    def speakers(self, channel: str) -> list[WorldItem]:
        """Items playing a PA channel as their emitted sound, switched on."""
        self._indexed()
        return [
            item
            for item_id in sorted(self._speakers.get(channel, ()))
            if (item := self.server.items.get(item_id)) is not None
            and item.params.get("enabled", True) is not False
            and item.parentItemId is None
        ]

    def transmitters(self, channel: str) -> list[WorldItem]:
        """Switched-on items sending their emitted sound to a channel, in id order."""
        self._indexed()
        return [
            item
            for item_id in sorted(self._transmitters.get(channel, ()))
            if (item := self.server.items.get(item_id)) is not None
            and item.params.get("enabled", True) is not False
            and item.parentItemId is None
        ]

    def feed(self, channel: str) -> ItemSoundPlayback | None:
        """What a channel's speakers play besides voices: its first transmitter's sound."""
        for item in self.transmitters(channel)[:1]:
            playback = self.server.item_runtime.sound_playback(item)
            if playback is None:
                # A built-in sound picked by path rather than from the library.
                reference = emit_reference(item)
                if reference and not reference.startswith("sound:"):
                    return ItemSoundPlayback(kind="recording", url=reference)
            elif playback.kind != "pa" and playback.url:
                return playback
        return None

    def project(
        self, item: WorldItem, playback: ItemSoundPlayback | None
    ) -> ItemSoundPlayback | None:
        """An item's outbound playback once PA sending is taken into account.

        A transmitter plays nothing where it stands; a speaker plays its
        channel's feed, keeping the channel id so voices still reach it, at
        the feed's volume times the channel's.
        """
        if item.type == MICROPHONE:
            return playback
        send = str(item.params.get("paChannel") or "")
        if send.startswith("sound:") and emit_reference(item):
            return ItemSoundPlayback(
                kind=playback.kind if playback is not None else "recording",
                channelId=send.removeprefix("sound:"),
                entryName=playback.entryName if playback is not None else None,
            )
        if playback is None or playback.kind != "pa" or playback.channelId is None:
            return playback
        feed = self.feed(f"sound:{playback.channelId}")
        if feed is None:
            return playback
        gain = (feed.gain or 1.0) * (playback.gain or 1.0)
        return feed.model_copy(
            update={
                "channelId": playback.channelId,
                "gain": None if gain == 1.0 else gain,
            }
        )

    def _feed_signature(self, channel: str) -> tuple[object, ...]:
        feed = self.feed(channel)
        if feed is None:
            return ()
        return (feed.kind, feed.url, feed.sequence, feed.entryName, feed.gain)

    async def publish_feeds(self) -> None:
        """Resend a channel's speakers when what its transmitter plays changes."""
        if not self._feeds and not self._indexed():
            return
        for channel in sorted(set(self._transmitters) | set(self._feeds)):
            signature = self._feed_signature(channel)
            if signature == self._feeds.get(channel, ()):
                continue
            if signature:
                self._feeds[channel] = signature
            else:
                self._feeds.pop(channel, None)
            for item_id in sorted(self._speakers.get(channel, ())):
                speaker = self.server.items.get(item_id)
                if speaker is not None:
                    await self.server.item_runtime.broadcast_item(speaker)

    def region_for(self, microphone: WorldItem, point: AcousticPoint | None = None):
        """The region a region-mode microphone plays to, or None."""
        regions = self.server.region_service
        if microphone.params.get("paMode") == "named region":
            name = str(microphone.params.get("paRegion", "")).strip().casefold()
            return next(
                (
                    region
                    for region in regions.regions.values()
                    if name and region.name.strip().casefold() == name
                ),
                None,
            )
        point = point or self._microphone_point(microphone)
        if point is None:
            return None
        found = regions.at_position(point.x, point.y, point.z)
        return found[0] if found else None

    def issues(self) -> list[str]:
        """Microphones and transmitters that would play to nowhere, for World issues."""
        found = []
        for item_id in sorted(self._indexed()):
            microphone = self.server.items.get(item_id)
            if microphone is None:
                continue
            mode = microphone.params.get("paMode", "channel")
            name = f"{microphone.title}, PA microphone"
            if mode == "channel":
                channel = str(microphone.params.get("paChannel", ""))
                sound = self.server.sound_library.find(channel.removeprefix("sound:"))
                if not channel or sound is None or sound.kind != "pa":
                    found.append(f"{name}: choose a PA channel.")
                elif not self.speakers(channel):
                    found.append(
                        f"{name}: no item plays {sound.name}. Choose the channel "
                        "as an item's emitted sound to make it a speaker."
                    )
            elif self.region_for(microphone) is None:
                if mode == "named region":
                    found.append(
                        f"{name}: no named region is called "
                        f"{microphone.params.get('paRegion') or 'anything yet'}."
                    )
                elif microphone.params.get("paOutside") == "nowhere":
                    found.append(
                        f"{name}: it is not in a named region, and it plays "
                        "nowhere outside them."
                    )
        for channel in sorted(self._transmitters):
            sending = self.transmitters(channel)
            sound = self.server.sound_library.find(channel.removeprefix("sound:"))
            if sound is None or not sending:
                continue
            if len(sending) > 1:
                found.append(
                    f"{sound.name}: {len(sending)} items send to it at once; "
                    f"only {sending[0].title} plays."
                )
            if not self.speakers(channel):
                found.append(
                    f"{sending[0].title}: no item plays {sound.name}. Choose the "
                    "channel as an item's emitted sound to make it a speaker."
                )
        return found
