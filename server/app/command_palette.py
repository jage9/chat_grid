"""Project the normal-mode command list from canonical world state on menu entry."""

import json
from pathlib import Path
from typing import TYPE_CHECKING

from .builder_catalog import builder_menu
from .item_geometry import nearest_item_cell
from .item_targets import ItemTargetProjection
from .models import CommandMenuRequestPacket, CommandMenuResultPacket

if TYPE_CHECKING:
    from .client import ClientConnection
    from .server import SignalingServer

COMMANDS: list[dict] = json.loads(
    Path(__file__).with_name("main_commands.json").read_text(encoding="utf-8")
)


def project(
    server: "SignalingServer",
    actor: "ClientConnection",
    request: CommandMenuRequestPacket,
) -> CommandMenuResultPacket:
    """Trust only local help/history facts, and filter to the client's supported actions."""
    targets = ItemTargetProjection(server.item_runtime, actor)
    peers = [
        peer
        for peer in server.clients.values()
        if peer is not actor and peer.world_ready and not peer.revoked
    ]
    can_create = server._client_has_permission(actor, "item.create") and (
        not actor.user_id or targets.owned_item_count < server.max_items_per_user
    )
    facts = {
        "mainHelpAvailable": request.localFacts.get("mainHelpAvailable", False),
        "chatMessageCount": request.localFacts.get("chatMessageCount", False),
        "voiceSendAllowed": server._client_has_permission(actor, "voice.send"),
        "hasAdminActions": bool(server._build_admin_menu_actions_for_client(actor)),
        "hasWorldBuilder": bool(builder_menu(actor.permissions or set())),
        "itemTypeCount": can_create,
        "visibleItemCount": any(
            item.carrierId is None
            and nearest_item_cell(item, actor.x, actor.y, actor.z) is not None
            for item in targets.items
        ),
        "userCount": bool(peers),
        "nearestUserCount": any(peer.z == actor.z for peer in peers),
        "hasCarriedItem": targets.has_nearby_action("drop"),
        "squareItemCount": targets.has_nearby_action("pickup"),
        "usableItemCount": targets.has_target("use"),
        "secondaryItemCount": targets.has_target("secondaryUse"),
        "nearbyDoorCount": bool(targets.doors),
        "nearbyKeypad": any("secondaryLabel" in door for door in targets.doors),
        "manageableItemCount": targets.has_target("manage"),
        "hasEditableItemTarget": targets.has_target("edit"),
        "hasInspectableItemTarget": targets.has_target("inspect"),
        "inElevator": bool(
            actor.elevator_id
            and actor.elevator_id in server.items
            and server._client_has_permission(actor, "item.use")
        ),
    }
    supported = set(request.supportedIds)
    rows = [
        {key: row[key] for key in ("id", "label", "shortcut", "tooltip", "section")}
        for row in COMMANDS
        if row["id"] in supported
        and (
            not row.get("permission")
            or server._client_has_permission(actor, row["permission"])
        )
        and (not row["whenAny"] or any(facts.get(key, False) for key in row["whenAny"]))
    ]
    return CommandMenuResultPacket(requestId=request.requestId, actions=rows)
