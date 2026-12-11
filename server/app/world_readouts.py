"""Canonical read-only world descriptions, target ordering and arrival discovery."""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import TYPE_CHECKING

from .acoustic_zones import client_acoustic_zone_id
from .builder_catalog import builder_menu
from .movement import COMPASS_NAMES, COMPASS_STEPS
from .client import ClientConnection
from .door_actions import available_actions
from .incline_service import Place
from .platform_exits import reachable_incline_entries, reachable_platform_exits
from .locate import distance_squared, locatable_items, locatable_users
from .item_targets import nearby_items
from .landmarks import DoorLandmark, Landmark, LandmarkKind, landmark_name, ordered
from .sound_library_actions import resource_issues
from .protocol_models.player import (
    BroadcastPositionPacket,
    LocationArrivalEntry,
    LocationArrivalPacket,
    NavigationDirection,
    TeleportTransitionPacket,
    WorldReadoutEntry,
    WorldReadoutPacket,
    WorldReadoutResultPacket,
)
from .protocol_models.common import CARDINAL_VECTORS
from .protocol_models.items import ItemRemovePacket, ItemUpsertPacket, WorldItem
from .protocol_models.spaces import Incline
from .protocol_models.session import WelcomePacket, WorldRestoredPacket

if TYPE_CHECKING:
    from .server import SignalingServer


def location(
    server: SignalingServer,
    x: float,
    y: float,
    z: float,
    riding: tuple[Incline, int] | None = None,
) -> str:
    """Name containing regions smallest first, then the platform after coordinates.

    A traveler on an incline uses their exact step and the incline name.
    """
    surface_name: str | None
    planar_position = None
    if riding:
        incline, progress = riding
        planar_position = x, y, incline.lowerZ
        place_x, place_y = incline.horizontal_tenths_at(progress)
        x, y, z = place_x / 10, place_y / 10, incline.tenths_at(progress) / 10
        surface_name = incline.name
    else:
        cell = int(x), int(y), int(z)
        platform = (
            server.platform_service.platform_at(*cell) if cell == (x, y, z) else None
        )
        surface_name = platform.name if platform else None
    coords = [f"{value:.1f}".removesuffix(".0") for value in (x, y, z)]
    parts = [
        *coords,
        *(
            region.name
            for region in server.region_service.at_position(
                x, y, z, planar_position=planar_position
            )
        ),
    ]
    if surface_name:
        parts.append(surface_name)
    return ", ".join(parts)


def incline_of(server: SignalingServer, person: ClientConnection) -> Incline | None:
    """Return the incline whose interior this person stands on."""
    riding = server.incline_service.position(person)
    return riding[0] if riding is not None else None


def relative(actor: Place, target: Place) -> str:
    """Describe straight-line distance and bearing, including exact incline height."""
    dx, dy = target.x - actor.x, target.y - actor.y
    dz = (target.tenths - actor.tenths) / 10
    vertical = "above" if dz > 0 else "below"
    if not dx and not dy:
        if not dz:
            return "here" if target == actor else "same square"
        height = abs(dz)
        value = f"{height:.1f}".removesuffix(".0")
        return f"{value} {'square' if height == 1 else 'squares'} {vertical}"

    octant = math.floor(math.atan2(dx, dy) / (math.pi / 4) + 0.5) % 8
    direction = COMPASS_NAMES[octant]
    if dz:
        if actor.incline_id is not None and actor.incline_id == target.incline_id:
            vertical = "uphill" if dz > 0 else "downhill"
        direction = f"{direction} and {vertical}"
    elif not dx or not dy:
        direction = f"directly {direction}"
    exact_distance = math.hypot(dx, dy, dz)
    distance = (
        round(exact_distance, 1)
        if exact_distance < 1
        else math.floor(exact_distance + 0.5)
    )
    return f"{distance} {'square' if distance == 1 else 'squares'} {direction}"


def item_label(item: WorldItem) -> str:
    """Name an item by its title; Inspect reads its type."""
    return item.title


def format_titles(titles: list[str]) -> str:
    """Preserve the shared English carrying announcement."""
    if len(titles) < 2:
        return "".join(titles)
    if len(titles) == 2:
        return " and ".join(titles)
    return ", ".join(titles[:-1]) + ", and " + titles[-1]


def entry(
    server: SignalingServer,
    actor: ClientConnection,
    kind: str,
    key: str,
    x: int,
    y: int,
    z: int,
) -> WorldReadoutEntry:
    """Resolve identity, naming and carried titles against the current world."""
    carrying = ""
    riding = None
    target = Place.square(x, y, z)
    if kind == "item":
        label = item_label(server.items[key])
    else:
        person = next(peer for peer in server.clients.values() if peer.id == key)
        label = person.nickname
        target = server.incline_service.place(person)
        riding = server.incline_service.position(person)
        titles = [item.title for item in server.item_service.find_carried_items(key)]
        if titles:
            carrying = ", carrying " + format_titles(titles)
    place = location(server, x, y, z, riding)
    direction = relative(server.incline_service.place(actor), target)
    return WorldReadoutEntry(
        id=key,
        label=label,
        x=x,
        y=y,
        z=z,
        location=place,
        direction=direction,
        carrying=carrying,
        presence="last seen now" if kind == "user" else "",
        description=f"{label}, {direction}, {place}{carrying}",
    )


def item_list(
    server: SignalingServer, actor: ClientConnection
) -> list[WorldReadoutEntry]:
    """The item list: every item not being held, nearest first."""
    candidates = sorted(
        locatable_items(actor, server.items.values()),
        key=lambda target: distance_squared(actor, target),
    )
    return [entry(server, actor, "item", key, x, y, z) for key, x, y, z in candidates]


def held_list(
    server: SignalingServer, actor: ClientConnection
) -> list[WorldReadoutEntry]:
    """The inventory: each item the actor holds, with its stack size, in pickup order."""
    place = location(server, actor.x, actor.y, actor.z)
    rows = []
    for item in server.item_service.find_carried_items(actor.id):
        label = server.item_runtime.quantity_title(item)
        rows.append(
            WorldReadoutEntry(
                id=item.id,
                label=label,
                x=actor.x,
                y=actor.y,
                z=actor.z,
                location=place,
                direction="held",
                description=label,
            )
        )
    return rows


def item_choices(
    server: SignalingServer, actor: ClientConnection
) -> list[dict[str, str]]:
    """Include authorized contained sources alongside the ordinary item choices."""
    held = [
        {"id": item.id, "label": f"{item.title}, held by you"}
        for item in server.item_service.find_carried_items(actor.id)
    ]
    live = [
        {"id": row.id, "label": row.description} for row in item_list(server, actor)
    ]
    contained = [
        {"id": item.id, "label": f"{item.title}, inside {parent.title}"}
        for item in server.item_service.contained.values()
        if server.item_runtime.contents_permission_error(actor, item) is None
        and (parent := server.item_service.find_item(item.parentItemId or ""))
        is not None
    ]
    return held + live + contained


def _world_issues(server: SignalingServer) -> list[str]:
    geometry = server.platform_service
    inclines = server.incline_service
    issues = [
        (
            f"{incline.name}, {end} at {x}, {y}, {z} has a fractional elevation. Adjust the steps or height change to meet a platform."
            if isinstance(z, float)
            else f"{incline.name}, {end} at {x}, {y}, {z} needs a platform."
        )
        for incline in sorted(
            inclines.inclines.values(), key=lambda i: (i.name.casefold(), i.id)
        )
        for end, (x, y, z) in inclines.unsupported_endpoints(incline)
    ]
    elevations = geometry.elevations
    for region in sorted(
        server.region_service.regions.values(), key=lambda r: (r.name.casefold(), r.id)
    ):
        if not any(region.startZ <= z <= region.endZ for z in elevations):
            support = (
                f"at elevation {region.startZ}"
                if region.startZ == region.endZ
                else f"between elevations {region.startZ} and {region.endZ}"
            )
            issues.append(f"{region.name}, named region: no platform {support}.")
    return [
        *issues,
        *server.elevator_service.issues(server.item_service.legacy_elevators),
        *server.world_store.migration_issues,
        *server.item_runtime.rules.issues(),
        *resource_issues(server),
    ]


LANDMARK_NOUNS = {
    "platform": "platform",
    "region": "named region",
    "ambiance": "ambiance",
    "wall": "wall",
    "door": "door",
    "travelator": "travelator",
    "incline": "incline",
    "elevator": "elevator",
}


def landmark_entities(
    server: SignalingServer,
) -> Iterator[tuple[LandmarkKind, Landmark]]:
    """Every World Builder structure, with its kind."""
    yield from (("platform", e) for e in server.platform_service.platforms.values())
    yield from (("region", e) for e in server.region_service.regions.values())
    yield from (("ambiance", e) for e in server.ambiance_service.ambiances.values())
    yield from (("wall", e) for e in server.structure_service.structures.values())
    yield from (
        ("door", DoorLandmark(wall, door))
        for wall in server.structure_service.structures.values()
        for door in wall.doors
    )
    yield from (
        ("travelator", e) for e in server.travelator_service.travelators.values()
    )
    yield from (("incline", e) for e in server.incline_service.inclines.values())
    yield from (("elevator", e) for e in server.elevator_service.elevators.values())


def landmark_list(
    server: SignalingServer, actor: ClientConnection
) -> list[WorldReadoutEntry]:
    """Every World Builder structure, nearest first from where the actor stands.

    `editable` marks the kinds the actor's World Builder can edit.
    """
    editable = {row["id"] for row in builder_menu(actor.permissions or set())}
    actor_place = server.incline_service.place(actor)
    origin = actor_place.x, actor_place.y, actor_place.tenths / 10
    rows = []
    for kind, entity, (x, y, z) in ordered(landmark_entities(server), *origin):
        name = landmark_name(entity)
        noun = LANDMARK_NOUNS[kind]
        parent = ""
        if isinstance(entity, DoorLandmark):
            parent = entity.wall.id
            noun = f"door in {entity.wall.title}"
        target = (
            actor_place
            if (x, y, z) == origin
            else Place(x, y, math.floor(z), None, round(z * 10))
        )
        direction = relative(actor_place, target)
        place = location(server, x, y, z)
        rows.append(
            WorldReadoutEntry(
                id=entity.id,
                label=name,
                x=x,
                y=y,
                z=z,
                location=place,
                direction=direction,
                landmark=kind,
                editable=(kind == "door" and "wall" in editable) or kind in editable,
                parent=parent,
                description=f"{name}, {noun}, {direction}, {place}",
            )
        )
    return rows


def readout(
    server: SignalingServer, actor: ClientConnection, packet: WorldReadoutPacket
) -> WorldReadoutResultPacket:
    """Compute one requested snapshot, never every player's list on each step."""
    result = WorldReadoutResultPacket(requestId=packet.requestId, kind=packet.kind)
    if packet.kind == "worldIssues":
        if not any(
            row["id"] == "worldIssues"
            for row in builder_menu(actor.permissions or set())
        ):
            result.text = "Viewing World issues requires permission to edit structures, platforms, or sounds."
            return result
        result.issues = _world_issues(server)
        if not result.issues:
            result.text = "No world issues found."
        return result
    people = locatable_users(actor, server.clients.values())
    if packet.kind == "users":
        result.entries = [
            entry(server, actor, "user", person.id, person.x, person.y, person.z)
            for person in sorted(people, key=lambda p: (p.nickname.casefold(), p.id))
        ]
    elif packet.kind == "items":
        result.entries = item_list(server, actor)
    elif packet.kind == "landmarks":
        result.entries = landmark_list(server, actor)
        # A platform's nearest point is the player's square only when its
        # geometry contains that square on the same floor. Keep it in the list.
        result.text = next(
            (
                row.description
                for row in result.entries
                if row.landmark != "platform"
                or (row.x, row.y, row.z) != (actor.x, actor.y, actor.z)
            ),
            "",
        )
    elif packet.kind == "people":
        names = [actor.nickname] + [
            p.nickname
            for p in sorted(people, key=lambda p: (p.nickname.casefold(), p.id))
        ]
        result.text = (
            f"{len(names)} {'user' if len(names) == 1 else 'users'}: "
            + ", ".join(names)
        )
    elif packet.kind == "held":
        result.entries = held_list(server, actor)
        titles = [row.label for row in result.entries]
        result.text = (
            "You are holding " + format_titles(titles) + "."
            if titles
            else "You are holding nothing."
        )
    else:
        structures = []
        riding = server.incline_service.position(actor)
        edges = server.structure_service.reachable_edges(actor)
        # One edge can hold a wall on each floor of a one-square incline.
        doors = {
            target["structureId"]: target
            for target in available_actions(server.structure_service, actor)
        }
        for direction, dx, dy in (
            ("north", 0, 1),
            ("south", 0, -1),
            ("east", 1, 0),
            ("west", -1, 0),
        ):
            walls = [
                wall
                for edge_dx, edge_dy, floor in edges
                if (edge_dx, edge_dy) == (dx, dy)
                for wall in server.structure_service.walls_crossed_for_move(
                    x=actor.x,
                    y=actor.y,
                    z=floor,
                    next_x=actor.x + dx,
                    next_y=actor.y + dy,
                )
            ]
            for wall in walls:
                target = doors.get(wall.id)
                if target:
                    original = server.structure_service.structures[
                        target["structureId"]
                    ]
                    door = next(d for d in original.doors if d.id == target["doorId"])
                    structures.append(
                        f"{door.title}, {direction}, {'open' if door.isOpen else 'closed'}, {'locked' if door.isLocked else 'unlocked'}"
                    )
                else:
                    structures.append(f"{wall.title} {direction}")
        result.hasStructures = bool(structures)
        result.text = location(server, actor.x, actor.y, actor.z, riding) + "."
        if structures:
            result.text += " Structures: " + ", ".join(structures) + "."
    return result


def project_arrival(
    server: SignalingServer, actor: ClientConnection, event: object
) -> LocationArrivalPacket | None:
    """Project only the moved recipient, remembering feature identities server-side."""
    if isinstance(event, BroadcastPositionPacket) and event.id != actor.id:
        return None
    if isinstance(event, TeleportTransitionPacket):
        if event.phase not in ("complete", "cancel"):
            return None
    elif isinstance(
        event, (BroadcastPositionPacket, ItemUpsertPacket, ItemRemovePacket)
    ):
        if server.item_runtime.is_teleporting(actor):
            return None
    if isinstance(event, (ItemUpsertPacket, ItemRemovePacket)):
        key = event.item.id if isinstance(event, ItemUpsertPacket) else event.itemId
        feature = f"item/{key}"
        current = set(actor.discovery_features)
        item = server.items.get(key)
        if (
            item is not None
            and item.carrierId is None
            and nearby_items(
                [item], actor, on_incline=server.item_runtime.on_incline(actor)
            )
        ):
            current.add(feature)
        else:
            current.discard(feature)
        actor.discovery_features = frozenset(current)
        return None
    # A ramp square can share coordinates with the floor below it, so being on
    # an incline is part of where the actor is.
    here = server.incline_service.place(actor)
    on = here.incline_id
    if isinstance(
        event, (WelcomePacket, WorldRestoredPacket, TeleportTransitionPacket)
    ):
        position = (actor.x, actor.y, actor.z, client_acoustic_zone_id(actor), on)
        baseline = (
            not isinstance(event, TeleportTransitionPacket) or event.phase == "cancel"
        )
    elif isinstance(event, BroadcastPositionPacket) and event.id == actor.id:
        position = (event.x, event.y, event.z, event.acousticZoneId, on)
        baseline = actor.discovery_position is None
    else:
        return None
    landed_from, actor.landed_from_incline_id = actor.landed_from_incline_id, None
    crossed_doors, actor.arrival_crossed_doors = (
        actor.arrival_crossed_doors,
        frozenset(),
    )
    if not isinstance(event, BroadcastPositionPacket) or event.movement is None:
        crossed_doors = frozenset()
    if (
        actor.discovery_position == position
        and actor.discovery_climb_progress == actor.incline_progress
        and not baseline
    ):
        return None
    incline = incline_of(server, actor)
    previous_position = actor.discovery_position
    crossing = (
        isinstance(event, BroadcastPositionPacket)
        and event.movement is not None
        and actor.elevator_id is None
        and previous_position is not None
        and previous_position[2] == position[2]
        and previous_position[3] == position[3]
        and 0
        < max(
            abs(position[0] - previous_position[0]),
            abs(position[1] - previous_position[1]),
        )
        <= 1
    )
    origin_platform = (
        server.platform_service.platform_at(*previous_position[:3])
        if crossing and previous_position is not None and previous_position[4] is None
        else None
    )
    origin_incline = previous_position[4] if crossing and previous_position else None
    current_platform = server.platform_service.platform_at(actor.x, actor.y, actor.z)
    features: dict[str, LocationArrivalEntry] = {}
    features.update(
        {
            f"region/{region.id}": _navigation_entry(region.name)
            for region in server.region_service.at_position(
                here.x,
                here.y,
                here.tenths / 10,
                planar_position=(actor.x, actor.y, incline.lowerZ) if incline else None,
            )
            if actor.elevator_id is None or region.startZ != region.endZ
        }
    )
    features.update(
        {
            f"item/{item.id}": LocationArrivalEntry(label=item_label(item))
            for item in nearby_items(
                server.items.values(),
                actor,
                on_incline=server.item_runtime.on_incline(actor),
            )
            if not item.carrierId
        }
    )
    features.update(_incline_features(server, actor, incline, landed_from))
    features.update(_elevator_features(server, actor, incline))
    for exit in reachable_platform_exits(server, actor):
        if (
            origin_platform is not None
            and exit.platform.id == origin_platform.id
            and (
                incline is not None
                or current_platform is None
                or current_platform.id != origin_platform.id
            )
        ):
            continue
        features[f"platform-exit/{exit.platform.id}"] = _navigation_entry(
            exit.label, exit.dx, exit.dy
        )
    for flight, progress, dx, dy in reachable_incline_entries(
        server, actor, include_closed=True
    ):
        if flight.id == origin_incline:
            continue
        direction = COMPASS_NAMES[COMPASS_STEPS.index((dx, dy))]
        closed = not flight.allows_entry_at(progress)
        label = (
            f"{flight.name}, closed entrance {direction}"
            if closed
            else f"{flight.name}, entrance {direction}"
        )
        features[f"incline-entry/{flight.id}/{direction}"] = _navigation_entry(
            label, dx, dy
        )
    for target in available_actions(server.structure_service, actor):
        if (target["structureId"], target["doorId"]) in crossed_doors:
            continue
        dx, dy = CARDINAL_VECTORS[target["direction"]]
        features[
            f"door/{target['doorId']}/{target['direction']}/{target['discoveryLabel']}"
        ] = _navigation_entry(target["discoveryLabel"], dx, dy)
    for peer in locatable_users(actor, server.clients.values()):
        if (
            server.incline_service.place(peer) == here
            and client_acoustic_zone_id(peer) == position[3]
        ):
            features[f"user/{peer.id}"] = LocationArrivalEntry(label=peer.nickname)
    previous = actor.discovery_features
    actor.discovery_position = position
    actor.discovery_climb_progress = actor.incline_progress
    actor.discovery_features = frozenset(features)
    if baseline:
        return None
    fresh = {key: value for key, value in features.items() if key not in previous}
    if not fresh:
        return None
    return LocationArrivalPacket(
        x=position[0],
        y=position[1],
        z=position[2],
        acousticZoneId=position[3],
        entries=list(fresh.values()),
        hasItem=any(key.startswith("item/") for key in fresh),
        hasUser=any(key.startswith("user/") for key in fresh),
    )


def _navigation_entry(
    label: str, dx: int = 0, dy: int = 0, dz: int = 0
) -> LocationArrivalEntry:
    return LocationArrivalEntry(
        label=label, navigation=NavigationDirection(dx=dx, dy=dy, dz=dz)
    )


def _elevator_features(
    server: SignalingServer, actor: ClientConnection, incline: Incline | None
) -> dict[str, LocationArrivalEntry]:
    """A served stop under the actor, centered; riders keep their car's key quietly."""
    if actor.elevator_id is not None:
        # Kept while riding, so passing stops or stepping out is not a discovery.
        return {f"elevator/{actor.elevator_id}": _navigation_entry("")}
    elevator = (
        server.elevator_service.at(actor.x, actor.y, actor.z)
        if incline is None
        else None
    )
    stop = elevator.served_at(actor.x, actor.y, actor.z) if elevator else None
    if elevator is None or stop is None:
        return {}
    label = f"{elevator.name}, {stop.name}" if stop.name else elevator.name
    return {f"elevator/{elevator.id}": _navigation_entry(label)}


def _incline_features(
    server: SignalingServer,
    actor: ClientConnection,
    incline: Incline | None,
    landed_from: str | None,
) -> dict[str, LocationArrivalEntry]:
    """Report incline entrances at endpoints without repeating surface names."""
    if incline is not None:
        return {}
    features: dict[str, LocationArrivalEntry] = {}
    if actor.elevator_id is None:
        for entrance in server.incline_service.entrances_at(
            actor.x, actor.y, actor.z, include_closed=True
        ):
            if entrance.incline.id != landed_from:
                # Keyed by what is said, so a wide staircase built from
                # parallel one-square inclines reads once along its foot.
                label = (
                    f"{entrance.label}, closed to entry"
                    if not entrance.enabled
                    else entrance.label
                )
                dx, dy = (
                    entrance.step
                    if entrance.incline.vector != (0, 0)
                    else entrance.facing_step
                )
                features[f"entrance/{label}"] = _navigation_entry(
                    label,
                    dx,
                    dy,
                    1 if entrance.end == "lower" else -1,
                )
    return features
