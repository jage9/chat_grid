"""Project authoritative paths for registered world sources and transient sounds."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .acoustic_zones import client_acoustic_zone_id
from .acoustic_environments import environment_id
from .acoustics import AcousticEvaluator, AcousticPoint
from .models import (
    AcousticTransmission,
    VoiceAcousticBarrier,
    WorldAcousticSource,
    WorldAcousticsPacket,
    WorldSoundPacket,
    ItemUseSoundPacket,
    ItemClockAnnouncePacket,
    ItemPianoNoteBroadcastPacket,
)

if TYPE_CHECKING:
    from .client import ClientConnection
    from .server import SignalingServer


class WorldAcoustics:
    """Resolve source geometry on the grid, retaining only device interpolation."""

    def __init__(self, server: SignalingServer) -> None:
        self.server = server
        self._snapshots: dict[str, str] = {}
        self._event: object | None = None
        self._evaluator: AcousticEvaluator | None = None
        self._paths: dict[tuple, AcousticTransmission] = {}
        self._transients: dict[str, dict[str, tuple[int, AcousticPoint]]] = {}

    def forget(self, listener_id: str) -> None:
        """Release cached recipient state on disconnect."""
        self._snapshots.pop(listener_id, None)
        self._transients.pop(listener_id, None)
        self._paths = {
            key: value for key, value in self._paths.items() if key[0] != listener_id
        }

    def _prepare(self, event: object) -> AcousticEvaluator:
        if self._event is not event or self._evaluator is None:
            if getattr(event, "type", None) == "world_restored":
                self._transients.clear()
            if getattr(event, "type", None) not in (
                "update_position",
                "elevator_position",
            ):
                self._paths.clear()
            self._event = event
            self._evaluator = AcousticEvaluator(
                self.server.structure_service,
                self.server.items,
                self.server.item_runtime.elevator.acoustic_phase,
            )
        return self._evaluator

    def _plan(
        self,
        evaluator: AcousticEvaluator,
        source: AcousticPoint,
        listener: ClientConnection,
    ) -> AcousticTransmission:
        key = (
            listener.id,
            listener.x,
            listener.y,
            listener.z,
            client_acoustic_zone_id(listener),
            source,
        )
        cached = self._paths.get(key)
        if cached is not None and not any(barrier.phase for barrier in cached.barriers):
            return cached
        plan = evaluator.plan(
            source,
            AcousticPoint(
                listener.x, listener.y, listener.z, client_acoustic_zone_id(listener)
            ),
        )
        result = AcousticTransmission(
            sourceEnvironmentId=environment_id(self.server, source),
            listenerEnvironmentId=environment_id(
                self.server,
                AcousticPoint(
                    listener.x,
                    listener.y,
                    listener.z,
                    client_acoustic_zone_id(listener),
                ),
            ),
            gain=plan.walls.gain,
            lowpassHz=plan.walls.lowpass_hz,
            barriers=[
                VoiceAcousticBarrier(
                    soundTransmission=b.sound_transmission,
                    occlusionLowpassHz=b.occlusion_lowpass_hz,
                    strength=b.strength,
                    phase=b.phase,
                )
                for b in plan.barriers
            ],
        )
        if len(self._paths) >= 50_000:
            self._paths.clear()
        self._paths[key] = result
        return result

    def snapshot(
        self, listener: ClientConnection, event: object
    ) -> WorldAcousticsPacket:
        """Resolve nearest bounded points, carried zones, cabins and ambiance."""
        evaluator = self._prepare(event)
        sources = []

        def add(
            identity: str,
            x: float,
            y: float,
            z: float,
            zone: str,
            radius: float | None = None,
        ) -> None:
            point = AcousticPoint(x, y, z, zone)
            distance = (
                (x - listener.x) ** 2 + (y - listener.y) ** 2 + (z - listener.z) ** 2
            ) ** 0.5
            plan = (
                self._plan(evaluator, point, listener)
                if radius is None or distance <= radius
                else AcousticTransmission(gain=0, lowpassHz=20_000, barriers=[])
            )
            sources.append(
                WorldAcousticSource(
                    id=identity, x=x, y=y, z=z, acousticZoneId=zone, **plan.model_dump()
                )
            )

        for peer in self.server.clients.values():
            add(
                "peer:" + peer.id,
                peer.x,
                peer.y,
                peer.z,
                client_acoustic_zone_id(peer),
                self.server.hearing_radius,
            )
        for item in self.server.items.values():
            floors = item.params.get("floorZs", [])
            floors = (
                [float(z) for z in floors if isinstance(z, (int, float))]
                if isinstance(floors, list)
                else []
            )
            z = (
                min(floors, key=lambda floor: abs(floor - listener.z))
                if floors
                else max(
                    item.z,
                    min(item.endZ if item.endZ is not None else item.z, listener.z),
                )
            )
            x = max(
                item.x, min(item.endX if item.endX is not None else item.x, listener.x)
            )
            y = max(
                item.y, min(item.endY if item.endY is not None else item.y, listener.y)
            )
            carrier = next(
                (c for c in self.server.clients.values() if c.id == item.carrierId),
                None,
            )
            zone = client_acoustic_zone_id(carrier) if carrier else f"floor:{z:g}"
            radius = max(
                self.server.hearing_radius,
                float(item.params.get("emitRange", self.server.hearing_radius)),
            )
            add("item:" + item.id, x, y, z, zone, radius)
            if item.type == "elevator":
                travel_z = self.server.item_runtime.elevator.travel_position(item)
                add(
                    "elevator:" + item.id,
                    item.x,
                    item.y,
                    travel_z
                    if travel_z is not None
                    else float(item.params.get("currentZ", item.z)),
                    "elevator:" + item.id,
                    radius,
                )
        for region in self.server.ambiance_service.ambiances.values():
            add(
                "ambiance:" + region.id,
                max(region.startX, min(region.endX, listener.x)),
                max(region.startY, min(region.endY, listener.y)),
                region.floorZ,
                f"floor:{region.floorZ}",
                max(region.fadeDistance, self.server.hearing_radius),
            )
        transients = self._transients.get(listener.id, {})
        now = self.server.item_service.now_ms()
        for identity, (expires, point) in tuple(transients.items()):
            if expires <= now:
                del transients[identity]
            else:
                add(identity, point.x, point.y, point.z, point.acoustic_zone_id)
        return WorldAcousticsPacket(sources=sources)

    def project(
        self, listener: ClientConnection, event: object
    ) -> WorldAcousticsPacket | None:
        """Suppress unchanged snapshots, while refreshing active cabin timelines."""
        packet = self.snapshot(listener, event)
        state = packet.model_dump(mode="json")
        value = json.dumps(state, sort_keys=True, separators=(",", ":"))
        if self._snapshots.get(listener.id) == value:
            return None
        self._snapshots[listener.id] = value
        return packet

    def transform(self, listener: ClientConnection, packet: object) -> object:
        """Attach a recipient plan to a transient sound without mutating the broadcast."""
        if not isinstance(
            packet,
            (
                WorldSoundPacket,
                ItemUseSoundPacket,
                ItemClockAnnouncePacket,
                ItemPianoNoteBroadcastPacket,
            ),
        ):
            return packet
        evaluator = self._prepare(packet)
        x, y, z = packet.x, packet.y, packet.z
        orientation = getattr(packet, "doorOrientation", None)
        if orientation == "horizontal" and listener.y < y:
            y -= 1
        if orientation == "vertical" and listener.x < x:
            x -= 1
        point = AcousticPoint(x, y, z, getattr(packet, "acousticZoneId", f"floor:{z}"))
        identity = f"transient:{x}:{y}:{z}:{point.acoustic_zone_id}"
        transients = self._transients.setdefault(listener.id, {})
        if identity not in transients and len(transients) >= 128:
            del transients[next(iter(transients))]
        transients[identity] = (self.server.item_service.now_ms() + 300_000, point)
        plan = self._plan(evaluator, point, listener).model_copy(
            update={"sourceId": identity}
        )
        return packet.model_copy(update={"acousticPlan": plan})
