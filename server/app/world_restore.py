"""Public world hydration and runtime reconciliation after an atomic restore."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import TYPE_CHECKING, TypedDict

from .acoustic_zones import client_position_packet
from .protocol_models.session import WorldRestoredPacket
from .channel_editor import public_entity as channel_entity
from .rectangle_editor import public_entity
from .builder_list import public_wall, with_list_entry

if TYPE_CHECKING:
    from .server import SignalingServer


class PublicWorld(TypedDict):
    """Authored world data visible to roster members."""

    items: list[dict]
    structures: list[dict]
    regions: list[dict]
    channels: list[dict]
    ambiances: list[dict]
    platforms: list[dict]
    travelators: list[dict]
    inclines: list[dict]
    elevators: list[dict]


def public_world(server: SignalingServer) -> PublicWorld:
    """Use the welcome packet's public representation for every full refresh."""
    return PublicWorld(
        platforms=[
            public_entity(server, value).model_dump(exclude_none=True)
            for value in server.platform_service.platforms.values()
        ],
        travelators=[
            with_list_entry(value).model_dump(exclude_none=True)
            for value in server.travelator_service.travelators.values()
        ],
        inclines=[
            with_list_entry(value).model_dump(exclude_none=True)
            for value in server.incline_service.inclines.values()
        ],
        elevators=[
            with_list_entry(
                server.world_playlists.elevator(server.elevator_runtime.public(value))
            ).model_dump(exclude_none=True)
            for value in server.elevator_service.elevators.values()
        ],
        items=[
            server.item_runtime.outbound_item(item).model_dump(exclude_none=True)
            for item in server.items.values()
        ],
        structures=[
            public_wall(server.structure_service, wall).model_dump(exclude_none=True)
            for wall in server.structure_service.structures.values()
        ],
        regions=[
            public_entity(server, region).model_dump(exclude_none=True)
            for region in server.region_service.regions.values()
        ],
        channels=[
            channel_entity(server, channel).model_dump(exclude_none=True)
            for channel in server.channel_service.channels.values()
        ],
        ambiances=[
            with_list_entry(server.world_playlists.ambiance(entry)).model_dump(
                exclude_none=True
            )
            for entry in server.ambiance_service.ambiances.values()
        ],
    )


def incline_landings(server: SignalingServer) -> dict[str, tuple[int, int, int]]:
    """Capture each incline rider's nearest endpoint before the world is replaced."""
    return {
        client.id: landing
        for client in server.clients.values()
        if (landing := server.incline_service.recovery_landing(client)) is not None
    }


async def reconcile_world_restore(
    server: SignalingServer, landings: Mapping[str, tuple[int, int, int]]
) -> None:
    """Retire old tasks before yielding, then publish the restored public world.

    `landings` holds the pre-restore endpoint for each incline rider, captured
    with `incline_landings`, so a rider never stays mid-flight on a replaced incline.
    """
    server.runtime_events.begin_restore()
    server.world_playlists.clear()
    items_running = server.item_runtime.running
    doors_running = server.door_runtime.running
    previous_riders = {
        client.id
        for client in server.clients.values()
        if client.riding_travelator_id is not None
    }
    travelators_running = server.travelator_runtime.running
    travelators_stopped = server.travelator_runtime.stop()
    doors_stopped = server.door_runtime.stop()
    elevators_stopped = server.elevator_runtime.shutdown()
    stopped = asyncio.gather(doors_stopped, travelators_stopped, elevators_stopped)
    reconciled = False
    try:
        await server.item_runtime.shutdown()
        await stopped
        corrected = []
        # Pending logins receive the restore after their first snapshot. Correct
        # their square before binding inventory to a platform that may be gone.
        for client in (server.clients | server.delivery.pending_admissions).values():
            if client.revoked:
                continue
            prior = (client.x, client.y, client.z, client.elevator_id)
            was_enclosed = client.acoustic_enclosure_zone_id is not None
            client.elevator_id = None
            client.acoustic_enclosure_zone_id = None
            client.motion_generation += 1
            client.incline_id = None
            client.incline_progress = None
            if client.id in landings:
                client.x, client.y, client.z = landings[client.id]
            # Walls occupy edges. A valid tile remains a valid standing position.
            if not server.platform_service.contains(client.x, client.y, client.z):
                landing = (
                    server.platform_service.landing_position(
                        client.x, client.y, client.z
                    )
                    if prior[3] is not None
                    else None
                )
                client.x, client.y, client.z = (
                    landing or server.platform_service.spawn()
                )
            position_changed = (
                client.x,
                client.y,
                client.z,
                client.elevator_id,
            ) != prior
            if position_changed:
                server._persist_client_position(client, force=True)
            if position_changed or client.id in previous_riders or was_enclosed:
                corrected.append(client)
            server.item_runtime.bind_inventory(client)
        # Recover missing holders before publishing the public world.
        if server.item_runtime.recover_orphaned():
            server._request_state_save()
        await server.runtime_events.seed_restore()
        await server.delivery.broadcast(
            WorldRestoredPacket(
                type="world_restored",
                soundLibrary=server.sound_library.catalog(),
                **public_world(server),
            )
        )
        for client in corrected:
            if server.clients.get(client.websocket) is client:
                await server.delivery.broadcast(client_position_packet(client))
        reconciled = True
    finally:
        # Both stops cancel synchronously. Drain their joins even when item
        # teardown raises first, avoiding orphaned cleanup awaitables.
        await asyncio.gather(stopped, return_exceptions=True)
        if not reconciled:
            await server.runtime_events.abort_restore()
        if items_running:
            await server.item_runtime.start()
        if doors_running:
            server.door_runtime.start()
        if travelators_running:
            server.travelator_runtime.start()
    await server.runtime_events.restored()
