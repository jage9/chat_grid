"""Project and apply sound library operations against the current authored world."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from pathlib import Path
import re
import base64
import hashlib
import hmac
import json
from typing import TYPE_CHECKING, Literal

from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from .builder_list import with_list_entry
from .playlist_editor import edit_playlist
from .item_playback import emit_reference
from .protocol_models.builder import AmbianceUpsertPacket, ElevatorUpsertPacket
from .protocol_models.context_actions import (
    ClientActionExecutor,
    InteractionAction,
    InteractionActionExecutor,
)
from .protocol_models.library import MAX_SOUND_NAME_LENGTH, SoundLibraryAction
from .item_rules.registry import RULE_KINDS
from .protocol_models.items import WorldItem
from .protocol_models.items import ItemInteractionView, ItemInteractionRow
from .sound_library import (
    LINK_PERMISSION,
    UPLOAD_PERMISSION,
    SoundLibrary,
    SoundLibraryRequest,
    SoundLibraryResult,
    SoundLibraryUpdate,
    SoundResource,
)
from .sound_sources import MAX_URL_LENGTH, SoundSourceError


def _link_kind_rows(purpose: str) -> list[tuple[str, str, str]]:
    """Return the linked source types permitted for this picker purpose."""
    rows = [
        ("recording", "Recording", "An audio file that ends."),
        ("stream", "Live stream", "A continuous live audio feed."),
        ("playlist", "Playlist", "An M3U or PLS list of public audio URLs."),
    ]
    if purpose == "one-shot":
        return [rows[0], rows[2]]
    return rows


def _link_kinds(purpose: str) -> set[str]:
    """Return allowed linked source kinds for a picker purpose."""
    return {kind for kind, _label, _tooltip in _link_kind_rows(purpose)}


def _offer(
    server: SignalingServer,
    client: ClientConnection,
    operation: str,
    sound_id: str | None = None,
    replacement_id: str | None = None,
    *,
    revision: str | None = None,
    purpose: str | None = None,
    kind: str | None = None,
) -> InteractionAction:
    """Bind an offered operation to the viewer and, for edits, the reviewed sound."""
    secret = server.sound_library.interaction_secret
    payload = json.dumps(
        {
            "client": client.id,
            "op": operation,
            "sound": sound_id,
            "replacement": replacement_id,
            "revision": revision,
            "purpose": purpose,
            "kind": kind,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    encoded = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    signature = hmac.new(secret, encoded.encode(), hashlib.sha256).hexdigest()
    return InteractionAction(
        id="sound-library", data={"token": f"{encoded}.{signature}"}
    )


def _resolve_offer(
    server: SignalingServer,
    client: ClientConnection,
    action: InteractionAction | None,
) -> tuple[str, str | None, str | None, str | None, str | None, str | None] | None:
    """Validate and decode the client-bound opaque action token."""
    if not action or action.id != "sound-library":
        return None
    token = action.data.get("token", "")
    try:
        encoded, signature = token.rsplit(".", 1)
        secret = server.sound_library.interaction_secret
        expected = hmac.new(secret, encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        payload = json.loads(
            base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        )
        if payload["client"] != client.id:
            return None
        operation = payload["op"]
        if operation not in {
            "add_link",
            "add_link:submit",
            "playlist",
            "test",
            "rename",
            "rename:submit",
            "replace_link",
            "replace_link:submit",
            "set_volume",
            "set_volume:submit",
            "replace_all",
            "replace_all:submit",
            "remove",
            "remove:submit",
        }:
            return None
        return (
            operation,
            payload["sound"],
            payload["replacement"],
            payload["revision"],
            payload.get("purpose"),
            payload.get("kind"),
        )
    except (KeyError, TypeError, ValueError):
        return None


def _sound_revision(sound: SoundResource) -> str:
    return hashlib.sha256(sound.model_dump_json().encode()).hexdigest()


def _descriptor(
    server: SignalingServer,
    client: ClientConnection,
    operation: str,
    label: str,
    tooltip: str,
    sound_id: str | None = None,
    replacement_id: str | None = None,
    source: Literal["sound", "link", "playlist"] | None = None,
    purpose: str | None = None,
) -> SoundLibraryAction:
    """Build one ordered user-facing library action backed by an opaque handle."""
    return SoundLibraryAction(
        id=operation,
        label=label,
        tooltip=tooltip,
        executor=InteractionActionExecutor(
            action=_offer(
                server, client, operation, sound_id, replacement_id, purpose=purpose
            )
        ),
        source=source,
    )


def _project_actions(
    server: SignalingServer,
    client: ClientConnection,
    sounds: list[dict],
    permissions: tuple[bool, bool],
    uses: dict[str, list[str]],
    purpose: str,
) -> tuple[list[SoundLibraryAction], dict[str, list[SoundLibraryAction]]]:
    """Return ordered current root and per-resource actions."""
    root = []
    if permissions[0]:
        root.append(
            _descriptor(
                server,
                client,
                "add_link",
                "Add link",
                "Publish a public audio link.",
                source="link",
                purpose=purpose,
            )
        )
    library = server.sound_library
    if permissions[1] and library.blob_dir is not None and library.chunk_bytes > 0:
        root.append(
            SoundLibraryAction(
                id="upload",
                label="Upload file",
                tooltip=f"Choose and publish an audio file. Maximum {library.max_upload_bytes / 1_000_000:g} MB.",
                executor=ClientActionExecutor(adapter="sound-library-upload"),
                source="sound",
            )
        )
    if purpose == "manage" and any(permissions):
        root.append(
            _descriptor(
                server,
                client,
                "playlist",
                "New playlist",
                "Build a playlist from existing library sounds.",
                source="playlist",
            )
        )
    per_resource = {}
    for sound in sounds:
        identifier = sound["id"]
        editable = server.sound_library.can_modify(identifier, permissions)
        actions = []
        if editable:
            actions.append(
                _descriptor(
                    server,
                    client,
                    "playlist" if sound["source"] == "playlist" else "test",
                    "Edit playlist" if sound["source"] == "playlist" else "Test source",
                    "Add, move or remove playlist entries."
                    if sound["source"] == "playlist"
                    else "Check the source and let the browser check playback.",
                    identifier,
                )
            )
            actions.append(
                _descriptor(
                    server,
                    client,
                    "rename",
                    "Rename",
                    "Change the library name while keeping assignments.",
                    identifier,
                )
            )
            if sound["source"] == "link":
                actions.append(
                    _descriptor(
                        server,
                        client,
                        "replace_link",
                        "Change URL",
                        "Change the URL while keeping the sound assignments.",
                        identifier,
                    )
                )
            elif sound["source"] == "upload":
                actions.append(
                    SoundLibraryAction(
                        id="replace_file",
                        label="Replace file",
                        tooltip="Upload a new recording for these assignments.",
                        executor=ClientActionExecutor(adapter="sound-library-upload"),
                        source="sound",
                    )
                )
            actions.append(
                _descriptor(
                    server,
                    client,
                    "set_volume",
                    f"Volume, {sound.get('volume', 100)} percent",
                    "Set how loud this sound plays everywhere it is used.",
                    identifier,
                )
            )
            if uses.get(identifier):
                actions.append(
                    _descriptor(
                        server,
                        client,
                        "replace_all",
                        "Replace all uses",
                        f"Assign a different sound to {len(uses[identifier])} sound fields.",
                        identifier,
                    )
                )
            if not uses.get(identifier):
                actions.append(
                    _descriptor(
                        server,
                        client,
                        "remove",
                        "Delete sound",
                        "Delete this unused library sound.",
                        identifier,
                    )
                )
        per_resource[identifier] = actions
    return root, per_resource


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
    for playlist in server.sound_library.resources.values():
        for member in playlist.members or []:
            uses[member].append(f"{playlist.name}, Playlist entry")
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


def _one_shot_assignments(server: SignalingServer) -> set[str]:
    """Collect direct references from fields that play a recording per event."""
    references = {
        wall.contactSound for wall in server.structure_service.structures.values()
    }
    for item in server.item_service.all_items():
        references.add(_use_reference(item))
        references.update(ref for *_, ref in _rule_sounds(item))
    return {ref[6:] for ref in references if ref.startswith("sound:")}


def _recording_required(server: SignalingServer) -> set[str]:
    """Include the last usable member of each assigned one-shot playlist."""
    assigned = _one_shot_assignments(server)
    required = assigned.copy()
    library = server.sound_library
    for identifier in assigned:
        sound = library.find(identifier)
        if sound and sound.members:
            recordings = {
                member
                for member in sound.members
                if library.one_shot_entries(f"sound:{member}")
            }
            if len(recordings) == 1:
                required.update(recordings)
    return required


def _replacement_rows(
    server: SignalingServer, sound_id: str, permissions: tuple[bool, bool]
) -> list[dict]:
    reference = f"sound:{sound_id}"
    one_shot = sound_id in _recording_required(server)
    has_ambiance = any(
        region.soundId == reference
        for region in server.ambiance_service.ambiances.values()
    ) or any(
        any(value == reference for _, _, value in _elevator_sounds(elevator))
        for elevator in server.elevator_service.elevators.values()
    )
    member = any(
        sound_id in (sound.members or [])
        for sound in server.sound_library.resources.values()
    )
    purpose = (
        "one-shot"
        if one_shot
        else "ambiance"
        if has_ambiance or member
        else "continuous"
    )
    return [
        entry
        for entry in server.sound_library.catalog(purpose, permissions)
        if entry["id"] != sound_id and not (member and entry["kind"] == "playlist")
    ]


def resource_issues(server: SignalingServer) -> list[str]:
    """Report missing assignments and the latest known test failure for used resources."""
    issues: list[str] = []
    one_shot_uses = _one_shot_assignments(server)
    for sound_id, usages in used_resources(server).items():
        sound = server.sound_library.find(sound_id)
        if sound is None:
            detail = "The assigned sound is missing."
        elif sound.blob and not server.sound_library.blob_exists(sound):
            detail = f"{sound.name} needs its uploaded recording."
        elif (
            sound.kind == "playlist"
            and sound_id in one_shot_uses
            and not server.sound_library.one_shot_entries(f"sound:{sound_id}")
        ):
            detail = f"{sound.name} has no available recordings for one-shot playback. Add a recording or choose another sound."
        elif sound.warning:
            detail = f"{sound.name}. {sound.warning}"
        else:
            continue
        issues.extend(f"{usage}. {detail}" for usage in usages)
    return sorted(issues, key=str.casefold)


def _interaction(
    server: SignalingServer,
    client: ClientConnection,
    packet: SoundLibraryRequest,
    permissions: tuple[bool, bool],
) -> SoundLibraryRequest | SoundLibraryResult:
    """Return a fresh view, or resolve its opaque submission to an internal intent."""
    if packet.interaction and packet.interaction.id == "playlist":
        if not any(permissions):
            raise SoundSourceError("You do not have permission to edit playlists.")
        draft = client.playlist_draft
        token = packet.interaction.data.get("token", "")
        if (
            draft
            and draft.offers.get(token) == ("save", "")
            and not server._consume_rate_limit(client, "item_changes")
        ):
            raise SoundSourceError("Wait before making another sound library change.")
        if (
            draft
            and draft.original
            and draft.offers.get(token) == ("save", "")
            and draft.original.id in _one_shot_assignments(server)
            and not any(
                server.sound_library.one_shot_entries(f"sound:{member}")
                for member in draft.members
            )
        ):
            raise SoundSourceError(
                "Keep a recording in this playlist while a one-shot sound uses it."
            )
        return edit_playlist(server.sound_library, client, packet)
    offer = _resolve_offer(server, client, packet.interaction)
    if offer is None:
        raise SoundSourceError(
            "This sound action is no longer available. Refresh the sound library."
        )
    operation, sound_id, replacement_id, revision, offered_purpose, offered_kind = offer
    resource = server.sound_library.find(sound_id) if sound_id else None
    if (
        resource is not None
        and revision is not None
        and _sound_revision(resource) != revision
    ):
        raise SoundSourceError("Sound changed. Review and retry.")

    if operation == "playlist":
        if not any(permissions) or (sound_id and resource is None):
            raise SoundSourceError("This playlist action is no longer available.")
        return edit_playlist(
            server.sound_library, client, packet, opening=True, original=resource
        )

    if operation.endswith(":submit"):
        action = operation.removesuffix(":submit")
        if action == "add_link":
            if packet.purpose != offered_purpose or packet.purpose not in {
                "one-shot",
                "continuous",
                "ambiance",
                "manage",
            }:
                raise SoundSourceError(
                    "This sound type choice is no longer available. Choose it again."
                )
            allowed = _link_kinds(packet.purpose)
            if offered_kind not in allowed:
                raise SoundSourceError(
                    "This sound type is not allowed for this sound field."
                )
            if packet.kind is not None and packet.kind != offered_kind:
                raise SoundSourceError("Choose the offered sound type.")
            if not permissions[0]:
                raise SoundSourceError(
                    "You do not have permission to add a sound link."
                )
            return packet.model_copy(update={"action": action, "kind": offered_kind})
        updates: dict[str, object] = {"action": action, "soundId": sound_id}
        if action == "rename":
            updates["name"] = packet.value
        elif action == "replace_link":
            updates["url"] = packet.value
        elif action == "set_volume":
            try:
                updates["volume"] = int(packet.value or "")
            except ValueError as exc:
                raise SoundSourceError("Enter a volume from 0 to 100 percent.") from exc
        elif action == "replace_all":
            updates["replacementId"] = replacement_id
        return packet.model_copy(update=updates)

    result = SoundLibraryResult(requestId=packet.requestId)
    if operation == "add_link":
        if not permissions[0]:
            raise SoundSourceError("You do not have permission to add a sound link.")
        if packet.purpose != offered_purpose:
            raise SoundSourceError(
                "This sound action is no longer available. Refresh the sound library."
            )
        result.next = ClientActionExecutor(adapter="sound-library-link-form")
        result.view = ItemInteractionView(
            id="sound-library-link-type",
            kind="list",
            title="Sound type",
            rows=[
                ItemInteractionRow(
                    id=kind,
                    label=label,
                    tooltip=tooltip,
                    action=_offer(
                        server,
                        client,
                        "add_link:submit",
                        purpose=packet.purpose,
                        kind=kind,
                    ),
                )
                for kind, label, tooltip in _link_kind_rows(packet.purpose)
            ],
        )
        return result

    if resource is None or not server.sound_library.can_modify(
        resource.id, permissions
    ):
        raise SoundSourceError(
            "This sound action is no longer available. Refresh the sound library."
        )
    if operation == "test":
        return packet.model_copy(update={"action": "test", "soundId": resource.id})

    revision = _sound_revision(resource)

    def submit(replacement_id: str | None = None) -> InteractionAction:
        return _offer(
            server,
            client,
            f"{operation}:submit",
            resource.id,
            replacement_id,
            revision=revision,
        )

    if operation in {"remove", "replace_all"}:
        count = len(used_resources(server).get(resource.id, []))
        if operation == "remove":
            if count:
                raise SoundSourceError(
                    f"This sound is used by {count} sound fields. Assign a replacement before removing it."
                )
            result.view = ItemInteractionView(
                id="sound-library-delete",
                kind="confirm",
                title="Delete sound",
                message=f"Delete {resource.name}?",
                submit=submit(),
                submitLabel="Delete",
            )
        else:
            if not count:
                raise SoundSourceError("This sound is no longer in use.")
            result.view = ItemInteractionView(
                id="sound-library-replacements",
                kind="list",
                title="Replace all uses",
                rows=[
                    ItemInteractionRow(
                        id=row["id"],
                        label=row["name"],
                        tooltip=f"Replace uses of {resource.name}.",
                        action=submit(row["id"]),
                    )
                    for row in _replacement_rows(server, resource.id, permissions)
                ],
            )
        return result

    if operation == "replace_link" and resource.source != "link":
        raise SoundSourceError("Choose a linked sound to change its URL.")
    field, label, value, limit = {
        "rename": ("name", "Name", resource.name, MAX_SOUND_NAME_LENGTH),
        "replace_link": ("url", "Public audio URL", resource.url or "", MAX_URL_LENGTH),
        "set_volume": (
            "volume",
            "Volume",
            str(100 if resource.volume is None else resource.volume),
            3,
        ),
    }[operation]
    result.view = ItemInteractionView(
        id=field,
        kind="text",
        title=label,
        label=label,
        value=value,
        maxLength=limit,
        submit=submit(),
    )
    return result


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

    try:
        if packet.action in {
            "add_link",
            "rename",
            "set_volume",
            "replace_link",
            "replace_all",
            "remove",
            "test",
        }:
            raise SoundSourceError(
                "Choose this action from the current sound library menu."
            )
        if packet.action == "context":
            resolved = _interaction(server, client, packet, permissions())
            if isinstance(resolved, SoundLibraryResult):
                if resolved.soundId:
                    await publish(server)
                    server._request_state_save()
                await server.delivery.send(client, resolved)
                return
            packet = resolved
    except (SoundSourceError, OSError) as exc:
        await server.delivery.send(
            client,
            SoundLibraryResult(requestId=packet.requestId, ok=False, message=str(exc)),
        )
        return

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

    capabilities = permissions()
    uses = (
        (
            used_resources(server)
            if packet.purpose == "manage" or any(capabilities)
            else {}
        )
        if packet.action == "list"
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
    if uses is not None and result.ok:
        result.actions, result.resourceActions = _project_actions(
            server,
            client,
            result.sounds or [],
            capabilities,
            uses,
            packet.purpose,
        )
    if packet.action == "test" and result.ok:
        result.next = ClientActionExecutor(adapter="sound-library-test-source")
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
    items = []
    rule_count = 0
    for item in server.item_service.all_items():
        fields = [field for field, _, value in _item_sounds(item) if value == old]
        uses = sum(ref == old for *_, ref in _rule_sounds(item))
        if fields or uses:
            items.append((item, fields, uses))
            rule_count += uses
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
            continuous=old_id not in _recording_required(server),
            allow_playlist=True,
        )
        if regions:
            server.sound_library.validate_ambiance(new)
        if elevators:
            server.sound_library.validate_ambiance(new, "elevator")
        replaced_members = server.sound_library.replace_members(old_id, new_id)
    except SoundSourceError as exc:
        result.message = str(exc)
        return result

    updated_definitions: set[str] = set()
    for item, fields, uses in items:
        if item.definitionId:
            if item.definitionId in updated_definitions:
                continue
            updated_definitions.add(item.definitionId)
        params = {**item.params, **dict.fromkeys(fields, new)}
        candidate = item.model_copy(update={"params": params})
        changed = set(fields)
        if uses:
            params["rules"] = deepcopy(params["rules"])
            for args, field, _, ref in _rule_sounds(candidate):
                if ref == old:
                    args[field] = new
            changed.add("rules")
        server.item_runtime.commit_authored_params(client, item, candidate, changed)
    for region in regions:
        region.soundId = new
    for wall in walls:
        wall.contactSound = new
    changed_elevators = [
        server.elevator_service.update(elevator.id, dict.fromkeys(fields, new))
        for elevator, fields in elevators
    ]
    server._request_state_save()
    if replaced_members:
        await publish(server)
    for item, _, _ in items:
        if item.id in server.item_service.items:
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
        sum(len(fields) for _, fields, _ in items)
        + replaced_members
        + rule_count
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
    await server.world_playlists.refresh()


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
