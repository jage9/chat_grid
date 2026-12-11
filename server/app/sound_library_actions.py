"""Project and apply sound library operations against the current authored world."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
from typing import TYPE_CHECKING

from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from .builder_list import with_list_entry
from .item_playback import emit_reference
from .protocol_models.builder import AmbianceUpsertPacket, ElevatorUpsertPacket
from .item_rules.registry import RULE_KINDS
from .protocol_models.items import WorldItem
from .sound_library import (
    LINK_PERMISSION,
    UPLOAD_PERMISSION,
    SoundLibrary,
    SoundLibraryRequest,
    SoundLibraryResult,
    SoundLibraryUpdate,
)
from .sound_sources import SoundSourceError

if TYPE_CHECKING:
    from .client import ClientConnection
    from .protocol_models.spaces import Elevator
    from .server import SignalingServer


def used_resources(server: SignalingServer) -> dict[str, list[str]]:
    """Identify shared resources used by item, ambiance, wall and elevator sounds."""
    uses: dict[str, list[str]] = defaultdict(list)
    for item in server.item_service.all_items():
        for _, label, reference in _item_sounds(item):
            if reference.startswith("sound:"):
                uses[reference[6:]].append(f"{item.title}, {label}")
        for _, _, number, reference in _rule_sounds(item):
            if reference.startswith("sound:"):
                uses[reference[6:]].append(f"{item.title}, rule {number}")
    for region in server.ambiance_service.ambiances.values():
        if region.soundId.startswith("sound:"):
            uses[region.soundId[6:]].append(f"{region.name}, Ambiance")
    for wall in server.structure_service.structures.values():
        if wall.contactSound.startswith("sound:"):
            uses[wall.contactSound[6:]].append(f"{wall.title}, Contact sound")
    for elevator in server.elevator_service.elevators.values():
        for _, label, reference in _elevator_sounds(elevator):
            if reference.startswith("sound:"):
                uses[reference[6:]].append(f"{elevator.name}, {label}")
    return uses


def _elevator_sounds(elevator: Elevator) -> tuple[tuple[str, str, str], ...]:
    return (
        ("emitSound", "Emitted sound", elevator.emitSound),
        ("outsideEmitSound", "Outside emitted sound", elevator.outsideEmitSound),
    )


def _rule_sounds(item: WorldItem) -> list[tuple[dict, str, int, str]]:
    """Return (args, field, rule number, reference) for each rule sound field."""
    found = []
    for number, rule in enumerate(item.params.get("rules", []), start=1):
        for part in (rule["when"], *rule["conditions"], *rule["actions"]):
            kind = RULE_KINDS.get(part["kind"])
            args = part.get("args", {})
            for field in kind.fields if kind else ():
                reference = args.get(field["id"])
                if field.get("valueType") == "sound" and isinstance(reference, str):
                    found.append((args, field["id"], number, reference))
    return found


def _use_reference(item: WorldItem) -> str:
    return str(item.params.get("useSound", item.useSound) or "").strip()


def _item_sounds(item: WorldItem) -> tuple[tuple[str, str, str], tuple[str, str, str]]:
    return (
        (
            "useSound",
            "Use sound",
            _use_reference(item),
        ),
        ("emitSound", "Emitted sound", emit_reference(item)),
    )


def _replacement_rows(
    server: SignalingServer, sound_id: str, permissions: tuple[bool, bool]
) -> list[dict]:
    reference = f"sound:{sound_id}"
    one_shot = any(
        wall.contactSound == reference
        for wall in server.structure_service.structures.values()
    ) or any(
        _use_reference(item) == reference
        or any(ref == reference for *_, ref in _rule_sounds(item))
        for item in server.item_service.all_items()
    )
    has_ambiance = any(
        region.soundId == reference
        for region in server.ambiance_service.ambiances.values()
    ) or any(
        any(value == reference for _, _, value in _elevator_sounds(elevator))
        for elevator in server.elevator_service.elevators.values()
    )
    purpose = "one-shot" if one_shot else "ambiance" if has_ambiance else "continuous"
    return [
        entry
        for entry in server.sound_library.catalog(purpose, permissions)
        if entry["id"] != sound_id
    ]


def resource_issues(server: SignalingServer) -> list[str]:
    """Report missing assignments and the latest known test failure for used resources."""
    issues: list[str] = []
    for sound_id, usages in used_resources(server).items():
        sound = server.sound_library.find(sound_id)
        if sound is None:
            detail = "The assigned sound is missing."
        elif sound.blob and not server.sound_library.blob_exists(sound):
            detail = f"{sound.name} needs its uploaded recording."
        elif sound.warning:
            detail = f"{sound.name}. {sound.warning}"
        else:
            continue
        issues.extend(f"{usage}. {detail}" for usage in usages)
    return sorted(issues, key=str.casefold)


async def handle(
    server: SignalingServer, client: ClientConnection, packet: SoundLibraryRequest
) -> None:
    """Recheck current permissions and broadcast successful catalog mutations."""

    def permissions() -> tuple[bool, bool]:
        return (
            not client.revoked
            and server._client_has_permission(client, LINK_PERMISSION),
            not client.revoked
            and server._client_has_permission(client, UPLOAD_PERMISSION),
        )

    if packet.action == "replace_all":
        result = await _replace_all(server, client, packet, permissions())
        await server.delivery.send(client, result)
        return
    if (
        packet.action == "list"
        and packet.purpose == "manage"
        and packet.soundId is not None
    ):
        result = SoundLibraryResult(requestId=packet.requestId)
        if server.sound_library.can_modify(packet.soundId, permissions()):
            result.sounds = _replacement_rows(server, packet.soundId, permissions())
        else:
            result.ok = False
            result.message = "You do not have permission to change this sound."
        await server.delivery.send(client, result)
        return
    uses = (
        used_resources(server)
        if packet.action == "list" and packet.purpose == "manage"
        else None
    )
    result, changed = await server.sound_library.handle(
        packet,
        owner=client.id,
        capabilities=permissions,
        usages=lambda identifier: (
            uses if uses is not None else used_resources(server)
        ).get(identifier, []),
        rate_allowed=lambda: server._consume_rate_limit(client, "item_changes"),
    )
    if changed:
        await publish(server)
        server._request_state_save()
    await server.delivery.send(client, result)


async def _replace_all(
    server: SignalingServer,
    client: ClientConnection,
    packet: SoundLibraryRequest,
    permissions: tuple[bool, bool],
) -> SoundLibraryResult:
    result = SoundLibraryResult(requestId=packet.requestId, ok=False)
    old_id = packet.soundId or ""
    new_id = packet.replacementId or ""
    if not server.sound_library.can_modify(old_id, permissions):
        result.message = "You do not have permission to change this sound."
        return result
    if not new_id or old_id == new_id:
        result.message = "Choose a different sound to replace these assignments."
        return result
    if not server._consume_rate_limit(client, "item_changes"):
        result.message = "Wait before making another sound library change."
        return result
    old = f"sound:{old_id}"
    new = f"sound:{new_id}"
    candidates = [
        (item, [field for field, _, value in _item_sounds(item) if value == old])
        for item in server.item_service.all_items()
    ]
    rule_uses = [
        (item, args, field)
        for item in server.item_service.all_items()
        for args, field, _, reference in _rule_sounds(item)
        if reference == old
    ]
    items = [
        (item, fields)
        for item, fields in candidates
        if fields or any(used is item for used, _, _ in rule_uses)
    ]
    regions = [
        region
        for region in server.ambiance_service.ambiances.values()
        if region.soundId == old
    ]
    walls = [
        wall
        for wall in server.structure_service.structures.values()
        if wall.contactSound == old
    ]
    elevators = [
        (
            elevator,
            [field for field, _, value in _elevator_sounds(elevator) if value == old],
        )
        for elevator in server.elevator_service.elevators.values()
        if any(value == old for _, _, value in _elevator_sounds(elevator))
    ]
    try:
        server.sound_library.validate_reference(
            new,
            continuous=not walls
            and not rule_uses
            and all("useSound" not in fields for _, fields in items),
        )
        if regions:
            server.sound_library.validate_ambiance(new)
        if elevators:
            server.sound_library.validate_ambiance(new, "elevator")
    except SoundSourceError as exc:
        result.message = str(exc)
        return result

    for _, args, field in rule_uses:
        args[field] = new
    for item, fields in items:
        item.params = {**item.params, **dict.fromkeys(fields, new)}
        if "emitSound" in fields:
            server.item_runtime.clear_playing_metadata(item)
        item.updatedAt = server.item_service.now_ms()
        item.updatedBy = client.user_id or client.id
        item.updatedByName = client.username or client.nickname
        item.version += 1
    for region in regions:
        region.soundId = new
    for wall in walls:
        wall.contactSound = new
    changed_elevators = [
        server.elevator_service.update(elevator.id, dict.fromkeys(fields, new))
        for elevator, fields in elevators
    ]
    server._request_state_save()
    for item, _ in items:
        await server.item_runtime.broadcast_item(item)
    for region in regions:
        await server.delivery.broadcast(
            AmbianceUpsertPacket(
                type="ambiance_upsert", ambiance=with_list_entry(region)
            )
        )
    for wall in walls:
        await server._publish_door_wall(wall)
    for elevator in changed_elevators:
        await server.delivery.broadcast(
            ElevatorUpsertPacket(elevator=server.elevator_runtime.public(elevator))
        )
    count = (
        sum(len(fields) for _, fields in items)
        + len(rule_uses)
        + len(regions)
        + len(walls)
        + sum(len(fields) for _, fields in elevators)
    )
    result.ok = True
    result.message = (
        f"Replaced {count} sound {'assignment' if count == 1 else 'assignments'}."
    )
    result.soundId = new_id
    return result


async def publish(server: SignalingServer) -> None:
    """Send current resource resolutions before publishing affected item playback."""
    await server.delivery.broadcast(
        SoundLibraryUpdate(sounds=server.sound_library.catalog())
    )
    await server.item_runtime.refresh_sound_resources()


def _audio_payload(path: Path, request: Request, mime: str) -> Response:
    headers = Headers()
    headers["Content-Type"] = mime
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Cache-Control"] = "public, max-age=31536000, immutable"
    headers["Accept-Ranges"] = "bytes"
    with path.open("rb") as stream:
        length = path.stat().st_size
        raw_range = request.headers.get("Range", "")
        if raw_range:
            match = re.fullmatch(r"bytes=([0-9]{0,12})-([0-9]{0,12})", raw_range)
            first, last = match.groups() if match else ("", "")
            if first:
                start, end = (
                    int(first),
                    min(int(last) if last else length - 1, length - 1),
                )
            else:
                start, end = max(0, length - int(last or 0)), length - 1
            if start > end:
                headers["Content-Range"] = f"bytes */{length}"
                return Response(416, "Range Not Satisfiable", headers, b"")
            stream.seek(start)
            headers["Content-Range"] = f"bytes {start}-{end}/{length}"
            return Response(
                206, "Partial Content", headers, stream.read(end - start + 1)
            )
        return Response(200, "OK", headers, stream.read())


def serve_asset(library: SoundLibrary, request: Request, identifier: str) -> Response:
    """Serve a published recording or a browser's requested byte range."""
    asset = library.blob_asset(identifier)
    if asset is not None:
        try:
            path, mime = asset
            return _audio_payload(path, request, mime)
        except FileNotFoundError:
            pass
    return Response(404, "Not Found", Headers(), b"Sound file not found.")
